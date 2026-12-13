"""Explainable-nudge field experiment (contribution C1).

Question: when a team sees *why* a candidate fits (which gap they fill), do they
invite more complementary and less similar candidates than when they see the
same ranking without explanations, and are those invitations accepted?

* Arms are assigned per project, deterministically from its id:
  ``explained`` (the normal interface) or ``ranked_only`` (identical ranking;
  scores, explanations, contribution bars and the coverage panel are hidden).
  The ranking is the same in both arms, so any difference comes from the
  explanation alone.
* Every candidate shown is logged as an impression with server-computed
  context (rank, added coverage G, similarity to the current team).
* An invitation copies the latest impression of that candidate for that project,
  so the analysis never depends on anything the browser reports.

Active only when EXPERIMENT_ENABLED is true and the database is the pilot
database (EXPERIMENT_DB), so demo data never mixes with study data.
"""

from __future__ import annotations

import hashlib
from typing import Any, Iterable, Literal

import numpy as np

from app.core.config import Settings
from app.services.auth import now

Arm = Literal["explained", "ranked_only"]
ARMS: tuple[Arm, ...] = ("explained", "ranked_only")


def experiment_active(settings: Settings) -> bool:
    return settings.experiment_enabled and settings.mongodb_db == settings.experiment_db


def arm_for(project_id: str, active: bool) -> Arm:
    if not active:
        return "explained"
    digest = hashlib.sha256(f"assembl-nudge-v1:{project_id}".encode()).digest()
    return ARMS[digest[0] % 2]


def similarity_to_team(candidate_vecs: dict[str, list[float] | None],
                       member_vecs: Iterable[list[float] | None]) -> dict[str, float | None]:
    """Mean cosine similarity between each candidate's profile embedding and the
    current members' embeddings (embeddings are already L2-normalised)."""
    members = [np.asarray(v) for v in member_vecs if v is not None]
    out: dict[str, float | None] = {}
    for cid, v in candidate_vecs.items():
        if v is None or not members:
            out[cid] = None
            continue
        c = np.asarray(v)
        out[cid] = float(np.mean([float(c @ m) for m in members]))
    return out


async def log_impressions(db, *, project_id, viewer_id, arm: Arm, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    ts = now()
    await db.impressions.insert_many([{**r, "project_id": project_id, "viewer_id": viewer_id, "arm": arm, "ts": ts}
                                      for r in rows])


async def invitation_context(db, project_id, candidate_id: str) -> dict[str, Any] | None:
    """Context of the most recent impression of this candidate for this project."""
    imp = await db.impressions.find_one({"project_id": project_id, "candidate_id": candidate_id},
                                        sort=[("ts", -1), ("_id", -1)])
    if not imp:
        return None
    return {k: imp.get(k) for k in ("arm", "rank", "score", "added_coverage", "f_gap", "sim_to_team", "net_dist", "featured", "mode")} | {
        "impression_ts": imp["ts"]}


def strip_explanations(payload: dict[str, Any]) -> dict[str, Any]:
    """The ranked_only view: same order, no reasons."""
    payload["team_coverage"] = None
    payload["active_weights"] = {}
    payload["configured_weights"] = {}
    payload["omitted_features"] = {}
    payload["warnings"] = []
    for c in payload["candidates"]:
        for key in ("score", "features", "added_coverage", "coverage_after", "explanation", "explanation_text",
                    "score_rank", "featured", "demand"):
            c[key] = None
    return payload
