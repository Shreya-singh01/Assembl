"""Glue between stored documents and the pure ranking engine.

Recommendations are computed on request and not cached: the result depends on
team membership, every candidate profile, the requirements, the weights and
the model version, and the computation is cheap once embeddings are cached.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import Any

import anyio
from bson import ObjectId

from app.core.errors import forbidden
from app.domain.coverage import team_coverage as team_coverage_report
from app.domain.engine import RankingResult, rank_candidates
from app.domain.joint import greedy_complete, independent_top_k
from app.domain.features import FeatureValue
from app.domain.models import IMPORTANCE_LABELS, RecommendationRequest
from app.domain.scoring import FEATURE_LABELS, INITIAL_WEIGHTS
from app.services import experiment
from app.services import market as market_svc
from app.services import network as network_svc
from app.services.embedding_store import EmbeddingStore
from app.services.profiles import empty_profile, public_profile, to_domain
from app.services.projects import get_project_for, to_spec, users_by_id

MAX_POOL = 2000


def _feature(fv: FeatureValue) -> dict[str, Any]:
    return {"value": fv.value, "status": fv.status}


def coverage_out(result: RankingResult, spec) -> dict[str, Any]:
    mandatory = {r.skill: r.mandatory for r in spec.requirements}
    return {
        "overall": result.team_coverage.overall,
        "complete": result.team_coverage.complete,
        "per_skill": [{
            "skill": s.skill, "importance": s.importance, "importance_label": IMPORTANCE_LABELS[s.importance],
            "desired_proficiency": s.desired_proficiency, "best_proficiency": s.best_proficiency,
            "coverage": s.coverage, "mandatory": mandatory[s.skill],
        } for s in result.team_coverage.per_skill],
    }


async def build_request(db, store: EmbeddingStore, project: dict) -> tuple[RecommendationRequest, dict[str, dict]]:
    member_ids = [m["user_id"] for m in project["members"]]
    team_docs = {d["_id"]: d async for d in db.profiles.find({"_id": {"$in": member_ids}})}
    team = tuple(to_domain(team_docs.get(uid) or empty_profile(uid)) for uid in member_ids)
    # Hidden profiles never leave the database; eligibility re-checks visibility anyway.
    cand_docs = [d async for d in db.profiles.find({"visible": True, "_id": {"$nin": member_ids}})
                 .sort("_id", 1).limit(MAX_POOL)]
    committed: set[str] = set()
    if project.get("event_key"):
        async for other in db.projects.find({"event_key": project["event_key"], "_id": {"$ne": project["_id"]}},
                                            {"members.user_id": 1}):
            committed.update(str(m["user_id"]) for m in other["members"])
    semantic = await store.semantic(project, cand_docs) if cand_docs else {}
    request = RecommendationRequest(
        project=to_spec(project), team=team, candidates=tuple(to_domain(d) for d in cand_docs),
        semantic=semantic, committed_elsewhere=frozenset(committed),
    )
    return request, {str(d["_id"]): d for d in cand_docs}


async def _balanced_order(db, store, project_id: str, ranked, market_cfg: dict, timeout_s: float):
    """Featured candidates (congestion-aware min-cost-flow assignment) first, then the rest
    in score order. Returns (ordered list, featured ids, view) or None if it took too long."""
    with anyio.move_on_after(timeout_s):
        view = await market_svc.get_market(db, store, **market_cfg)
        featured = set(view.featured_for(project_id))
        ordered = [r for r in ranked if r.candidate_id in featured] + [r for r in ranked if r.candidate_id not in featured]
        return [replace(r, rank=i + 1) for i, r in enumerate(ordered)], featured, view
    return None


async def recommend(db, store: EmbeddingStore, user: dict, project_id: str, *, limit: int, offset: int,
                    timeout_s: float, experiment_on: bool = False, market_cfg: dict | None = None) -> dict[str, Any]:
    project = await get_project_for(db, project_id, user)
    if project["owner_id"] != user["_id"]:
        raise forbidden("Only the project creator can view candidate recommendations")
    with anyio.fail_after(timeout_s):
        request, docs = await build_request(db, store, project)
        result = await anyio.to_thread.run_sync(rank_candidates, request, INITIAL_WEIGHTS)
    spec = request.project
    ranked, featured, view, warnings = result.ranked, set(), None, list(result.warnings)
    score_rank = {r.candidate_id: r.rank for r in result.ranked}
    mode = "independent"
    if market_cfg and ranked and result.status == "ok" and project["status"] == "open":
        balanced = await _balanced_order(db, store, project_id, ranked, market_cfg, timeout_s)
        if balanced:
            ranked, featured, view = balanced
            mode = "balanced"
        else:
            warnings.append("Balancing across teams took too long; showing pure score order.")
    page = ranked[offset: offset + limit]
    users = await users_by_id(db, [ObjectId(r.candidate_id) for r in page])
    pending = {
        str(i["candidate_id"]): i["status"]
        async for i in db.invitations.find({"project_id": project["_id"], "status": "pending"}, {"candidate_id": 1, "status": 1})
    }
    excluded = Counter(r.code.value for d in result.excluded for r in d.failures)
    arm = experiment.arm_for(project_id, experiment_on)
    if experiment_on and page:
        member_docs = [d async for d in db.profiles.find({"_id": {"$in": [m["user_id"] for m in project["members"]]}})]
        cand_vecs = await store.profile_vectors([docs[r.candidate_id] for r in page])
        member_vecs = (await store.profile_vectors(member_docs)).values() if member_docs else []
        sims = experiment.similarity_to_team(cand_vecs, member_vecs)
        graph = await network_svc.build_graph(db)
        dists = network_svc.team_distances(graph, [str(m["user_id"]) for m in project["members"]],
                                           [r.candidate_id for r in page])
        await experiment.log_impressions(db, project_id=project["_id"], viewer_id=user["_id"], arm=arm, rows=[{
            "candidate_id": r.candidate_id, "rank": r.rank, "score": r.score, "added_coverage": r.gain,
            "f_gap": r.features["gap"].value, "sim_to_team": sims.get(r.candidate_id),
            "net_dist": dists.get(r.candidate_id), "featured": r.candidate_id in featured, "mode": mode,
        } for r in page])
    payload = {
        "arm": arm,
        "mode": mode,
        "project_id": project_id,
        "status": "closed" if project["status"] != "open" else result.status,
        "open_positions": result.open_positions,
        "team_size": len(request.team),
        "team_coverage": coverage_out(result, spec),
        "team_slots": None if result.team_slots.slots is None else len(result.team_slots.slots),
        "configured_weights": result.configured_weights,
        "active_weights": result.active_weights,
        "feature_labels": FEATURE_LABELS,
        "omitted_features": result.omitted_features,
        "weights_renormalized": result.weights_renormalized,
        "warnings": warnings,
        "encoder": store.encoder.model_id,
        "pool": {"considered": len(request.candidates), "eligible": len(result.ranked),
                 "excluded": len(result.excluded), "excluded_by_reason": dict(excluded)},
        "total": len(ranked),
        "limit": limit,
        "offset": offset,
        "candidates": [{
            "rank": r.rank,
            "score_rank": score_rank[r.candidate_id],
            "featured": r.candidate_id in featured,
            "demand": view.demand_elsewhere(project_id, r.candidate_id) if view else None,
            "score": r.score,
            "features": {k: _feature(v) for k, v in r.features.items()},
            "added_coverage": r.gain,
            "coverage_after": r.coverage_after,
            "explanation": r.explanation,
            "explanation_text": r.explanation_text,
            "invitation_status": pending.get(r.candidate_id),
            "profile": public_profile(docs[r.candidate_id], users.get(ObjectId(r.candidate_id))
                                      or {"display_name": "Unknown", "handle": None}),
        } for r in page],
        "notice": "Scores rank candidates for this request only. They are not probabilities of team success; "
                  "proficiency is self-reported.",
    }
    return experiment.strip_explanations(payload) if arm == "ranked_only" else payload


async def recommend_set(db, store: EmbeddingStore, user: dict, project_id: str, *, k: int, lam: float,
                        timeout_s: float, experiment_on: bool = False) -> dict[str, Any]:
    """Joint completion of k open positions (greedy, (1 - 1/e) guarantee; see domain/joint.py)."""
    project = await get_project_for(db, project_id, user)
    if project["owner_id"] != user["_id"]:
        raise forbidden("Only the project creator can view candidate recommendations")
    arm = experiment.arm_for(project_id, experiment_on)
    if arm == "ranked_only":  # the set panel is an explanation; withheld in the control arm
        return {"arm": arm, "available": False}
    with anyio.fail_after(timeout_s):
        request, docs = await build_request(db, store, project)
        joint, top = await anyio.to_thread.run_sync(
            lambda: (greedy_complete(request, k, lam), independent_top_k(request, k, lam)))
    users = await users_by_id(db, [ObjectId(c) for c in joint.candidate_ids])
    reqs = request.project.requirements
    chosen = {c.user_id: c for c in request.candidates if c.user_id in set(joint.candidate_ids)}
    covered_by: dict[str, list[str]] = {}
    for req in reqs:
        for cid in joint.candidate_ids:
            if chosen[cid].proficiency(req.skill) > 0:
                covered_by.setdefault(req.skill, []).append(cid)
    after = {s.skill: s.coverage for s in team_coverage_report(reqs, [*request.team, *chosen.values()]).per_skill}
    return {
        "arm": arm, "available": joint.status == "ok", "status": joint.status, "k": joint.k, "lam": lam,
        "coverage_before": joint.coverage_before, "coverage_after": joint.coverage_after,
        "independent_top_k": {"candidate_ids": top.candidate_ids, "coverage_after": top.coverage_after,
                              "redundant": list(top.redundant)},
        "members": [{
            "step": p.step, "added_coverage": p.added_coverage, "quality": p.quality,
            "covers": [s for s, ids in covered_by.items() if p.candidate_id in ids],
            "profile": public_profile(docs[p.candidate_id], users.get(ObjectId(p.candidate_id))
                                      or {"display_name": "Unknown", "handle": None}),
        } for p in joint.picks],
        "still_open": [s for s, v in after.items() if v < 1.0 - 1e-9],
        "redundant": list(joint.redundant),
        "guarantee": "Greedy selection of a set; at least 63% (1 - 1/e) of the best possible set for this objective.",
    }


async def team_coverage(db, user: dict, project_id: str) -> dict[str, Any]:
    """Coverage of the current team; visible to anyone who can see the project."""
    project = await get_project_for(db, project_id, user)
    member_ids = [m["user_id"] for m in project["members"]]
    team_docs = {d["_id"]: d async for d in db.profiles.find({"_id": {"$in": member_ids}})}
    team = tuple(to_domain(team_docs.get(uid) or empty_profile(uid)) for uid in member_ids)
    spec = to_spec(project)
    result = rank_candidates(RecommendationRequest(spec, team, (), {}), INITIAL_WEIGHTS)
    return coverage_out(result, spec)
