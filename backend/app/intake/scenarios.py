"""Build REAL research scenarios from intake data (paper Section 4.6).

Each consenting team form becomes one scenario: its project and requirements,
its current team (the respondent plus listed teammates, resolved by e-mail),
and a candidate pool of every other student from the same college who gave
research consent. E-mails are replaced by salted pseudonymous ids; names,
e-mails and links never enter the scenario file.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from app.research.scenario import scenario_from_dict

from .store import pseudonym_salt


_STOP = {"of", "for", "and", "the", "&", "in", "at"}


def college_key(name: str | None) -> str:
    """Spelling-insensitive college key: a multi-word name becomes its acronym, so
    'Indira Gandhi Delhi Technical University for Women' and 'IGDTUW' match,
    as do 'Maharaja Surajmal Institute of Technology' and 'MSIT'."""
    words = [w for w in re.split(r"[^a-z0-9]+", (name or "").lower()) if w]
    if len(words) >= 3:
        return "".join(w[0] for w in words if w not in _STOP)
    return "".join(words)


def _pseudo(salt: str, kind: str, value: str) -> str:
    return f"{kind}-" + hashlib.sha256(f"{salt}:{kind}:{value}".encode()).hexdigest()[:10]


def _student(doc: dict[str, Any], pid: str) -> dict[str, Any]:
    p = doc["profile"]
    return {
        "user_id": pid,
        "skills": {s["label"]: s["proficiency"] for s in p.get("skills", [])},
        "declared_absent": p.get("declared_absent", []),
        "year": p.get("year"), "branch": p.get("branch"),
        "primary_roles": p.get("primary_roles", []), "secondary_roles": p.get("secondary_roles", []),
        "interests": p.get("interests", []),
        "project_summaries": [" ".join(x for x in (pr.get("title", ""), pr.get("contribution", "")) if x)
                              for pr in p.get("projects", [])],
        "availability": p.get("availability"), "weekly_hours": p.get("weekly_hours"), "work_mode": p.get("work_mode"),
    }


async def build_real_scenarios(db) -> tuple[list[dict[str, Any]], list[str]]:
    salt = await pseudonym_salt(db)
    students = {d["email"]: d async for d in db.intake_students.find({"consent.research_use": True})}
    scenarios, warnings = [], []
    async for team in db.intake_teams.find({"consent.research_use": True}).sort("created_at", 1):
        title = team["project"]["title"]
        member_emails = [team["contact_email"], *team.get("member_emails", [])]
        missing = [e for e in member_emails if e not in students]
        if team["contact_email"] in missing:
            warnings.append(f"team '{title}': the respondent has no consenting student profile; skipped")
            continue
        if missing:
            warnings.append(f"team '{title}': {len(missing)} teammate(s) without a consenting profile were left out")
        members = [e for e in member_emails if e in students]
        college = college_key(team.get("college") or students[team["contact_email"]].get("college"))
        pool = [e for e, d in students.items()
                if e not in members and (not college or college_key(d.get("college")) == college)]
        if not pool:
            warnings.append(f"team '{title}': no candidates from the same college; skipped")
            continue
        sid = _pseudo(salt, "team", f"{team['contact_email']}:{team['title_key']}")
        project = {k: v for k, v in team["project"].items() if k not in ("creator_role",)}
        owner_role = (team["project"].get("creator_role") or "").lower()
        project["vacant_roles"] = [r for r in project.get("vacant_roles", []) if r.lower() != owner_role]
        scen = {
            "scenario_id": f"REAL-{sid}", "base_project_id": sid, "provenance": "real",
            "notes": "Built from consenting intake responses; ids are salted pseudonyms.",
            "project": {**project, "project_id": sid},
            "team": [_student(students[e], _pseudo(salt, "student", e)) for e in members],
            "candidates": [_student(students[e], _pseudo(salt, "student", e)) for e in sorted(pool)],
            "judgments": [], "judgment_provenance": "none",
        }
        scenario_from_dict(scen)  # validate before writing
        scenarios.append(scen)
    return scenarios, warnings
