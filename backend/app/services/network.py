"""Collaboration network: who has worked with whom (for the C1 experiment).

Nodes are users; two users are linked when they are, or were, members of the
same project (current members, the creator, and everyone who ever joined,
from the project history). Edge weight = number of shared projects.

`team_distance` is how far a candidate is from the team: 1 = already worked
with a current member, 2 = a collaborator of a collaborator, None = no path.
It is used only to *measure* whether explanations lead teams beyond familiar
people (homophily); it is never a ranking input, because ranking on
familiarity would reinforce exactly the bias the study examines.
"""

from __future__ import annotations

import hashlib
import itertools
import time
from typing import Iterable

import networkx as nx

TTL_S = 300
_cache: dict[str, tuple[float, str, nx.Graph]] = {}


def graph_from_projects(projects: Iterable[dict]) -> nx.Graph:
    g = nx.Graph()
    for p in projects:
        people = {str(m["user_id"]) for m in p.get("members", [])}
        if p.get("owner_id"):
            people.add(str(p["owner_id"]))
        people |= {str(h["user_id"]) for h in p.get("history", []) if h.get("type") == "joined" and h.get("user_id")}
        g.add_nodes_from(sorted(people))
        for a, b in itertools.combinations(sorted(people), 2):
            w = g.get_edge_data(a, b, {}).get("weight", 0)
            g.add_edge(a, b, weight=w + 1)
    return g


async def build_graph(db) -> nx.Graph:
    fields = {"members.user_id": 1, "owner_id": 1, "history.type": 1, "history.user_id": 1}
    docs = [p async for p in db.projects.find({}, fields).sort("_id", 1)]
    h = hashlib.sha256()
    for p in docs:
        h.update(f"{p['_id']}:{len(p.get('members', []))}:{len(p.get('history', []))}".encode())
    key, fp = db.name, h.hexdigest()
    hit = _cache.get(key)
    if hit and hit[1] == fp and time.monotonic() - hit[0] < TTL_S:
        return hit[2]
    g = graph_from_projects(docs)
    _cache[key] = (time.monotonic(), fp, g)
    return g


def team_distances(g: nx.Graph, team_ids: Iterable[str], candidate_ids: Iterable[str]) -> dict[str, int | None]:
    """Hop distance from each candidate to the nearest team member (None = unreachable)."""
    sources = [t for t in map(str, team_ids) if t in g]
    lengths = nx.multi_source_dijkstra_path_length(g, sources, weight=None) if sources else {}
    return {c: lengths.get(str(c)) for c in candidate_ids}


def describe(g: nx.Graph) -> dict:
    """Summary statistics for the paper (structure of the collaboration network)."""
    from networkx.algorithms import community

    degrees = [d for _, d in g.degree()]
    comps = sorted((len(c) for c in nx.connected_components(g)), reverse=True)
    parts = community.greedy_modularity_communities(g, weight="weight") if g.number_of_edges() else []
    return {
        "nodes": g.number_of_nodes(),
        "edges": g.number_of_edges(),
        "components": len(comps),
        "largest_component": comps[0] if comps else 0,
        "isolated": sum(1 for d in degrees if d == 0),
        "mean_degree": (sum(degrees) / len(degrees)) if degrees else 0.0,
        "max_degree": max(degrees, default=0),
        "avg_clustering": nx.average_clustering(g) if g.number_of_nodes() else 0.0,
        "communities": len(parts),
        "modularity": community.modularity(g, parts, weight="weight") if parts else None,
        "degree_histogram": nx.degree_histogram(g),
    }


def clear_cache() -> None:
    _cache.clear()
