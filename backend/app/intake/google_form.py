"""Google Forms CSV export -> validated intake records.

Every row becomes either a record or a list of problems. Answers that are
usable but not in the expected format are accepted with an *adjustment note*
(`ParsedRow.notes`, stored with the record as `import_notes`), so nothing is
silently dropped or changed: e.g. free-text "other skills" without a level are
ignored, over-long skill lists are trimmed to the strongest entries, and a
mandatory skill that was not also rated becomes an essential requirement. The paper's unknown-versus-absent rule is preserved:
a blank skill row means *not stated*, "Don't have it" means *declared absent*,
and "Prefer not to say" for availability stores null (not an empty list).
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.schemas.profiles import ProfileIn
from app.schemas.projects import ProjectIn

from . import form_spec as F


@dataclass
class ParsedRow:
    line: int
    record: dict[str, Any] | None = None
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    """adjustments made to an accepted row (reported, and stored as import_notes)."""


def read_csv(text: str) -> list[dict[str, str]]:
    if text.startswith("﻿"):
        text = text[1:]
    return [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(io.StringIO(text))]


def _split(value: str) -> list[str]:
    return [p.strip() for p in re.split(r"[,;\n]", value or "") if p.strip()]


def _email(row: dict[str, str]) -> str:
    return (row.get(F.EMAIL_AUTO) or row.get(F.EMAIL_MANUAL) or "").strip().lower()


def _yes(value: str) -> bool:
    return (value or "").strip().lower() in ("yes", "y", "true", "i agree")


def _level(value: str) -> int | None:
    m = re.match(r"\s*([1-4])\b", value or "")
    return int(m.group(1)) if m else None


def _int(value: str, lo: int, hi: int, what: str, problems: list[str]) -> int | None:
    if not value or value == "Prefer not to say":
        return None
    try:
        n = int(float(value))
    except ValueError:
        problems.append(f"{what}: '{value}' is not a number")
        return None
    if not lo <= n <= hi:
        problems.append(f"{what}: {n} is outside {lo}-{hi}")
        return None
    return n


def _mode(value: str) -> str | None:
    return F.MODES.get((value or "").strip())


MAX_SKILLS, MAX_REQUIREMENTS = 40, 20
_NOT_AN_ANSWER = {"", "-", "na", "n/a", "none", "nil", "no", "nothing", "good", "ok", "nan"}
_TRIPLE = re.compile(r"([A-Za-z][^,:;\n]*?)\s*:\s*([1-3])\s*:\s*([1-4])")
_PAIR = re.compile(r"([A-Za-z][^,:;\n]*?)\s*:\s*([1-4])\b")


def _other_skills(value: str, notes: list[str]) -> list[dict]:
    """'skill:level' items; separators may be commas, semicolons, new lines or just spaces."""
    found = [{"label": m.group(1).strip(), "proficiency": int(m.group(2))} for m in _PAIR.finditer(value or "")]
    rest = _PAIR.sub(" ", value or "")
    for item in _split(rest):
        if item.strip().lower().strip(".") in _NOT_AN_ANSWER:
            continue
        notes.append(f"other skills: ignored '{item[:60]}' (no level given; use skill:level)")
    return found


def _pydantic_problems(exc: ValidationError) -> list[str]:
    return [f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in exc.errors()]


# ---------------------------------------------------------------------------
# Student profile form
# ---------------------------------------------------------------------------

def parse_student_row(row: dict[str, str], line: int, source: str = "google_form") -> ParsedRow:
    out = ParsedRow(line)
    p = out.problems
    email = _email(row)
    if not email or "@" not in email:
        p.append("missing or invalid e-mail")
    if not _yes(row.get(F.CONSENT_PARTICIPATE, "")):
        p.append("no consent to take part: row not stored")
        return out

    skills, absent = [], []
    for s in F.FORM_SKILLS:
        v = row.get(F.grid_col(F.S_SKILLS, s), "")
        if not v:
            continue                                  # blank -> not stated
        if v.lower().startswith("don't have"):
            absent.append(s)                          # explicit "none"
        elif (lvl := _level(v)) is not None:
            skills.append({"label": s, "proficiency": lvl})
        else:
            p.append(f"skill {s}: unrecognised answer '{v}'")
    skills += _other_skills(row.get(F.S_OTHER_SKILLS, ""), out.notes)
    if len(skills) > MAX_SKILLS:
        order = sorted(range(len(skills)), key=lambda i: (-skills[i]["proficiency"], i))[:MAX_SKILLS]
        dropped = [skills[i]["label"] for i in range(len(skills)) if i not in set(order)]
        skills = [skills[i] for i in sorted(order)]
        out.notes.append(f"skills: kept the {MAX_SKILLS} strongest of {MAX_SKILLS + len(dropped)}; "
                         f"dropped {', '.join(dropped)}")

    share = row.get(F.S_SHARE_AVAILABILITY, "")
    availability: list[str] | None
    if share == F.SHARE_NO or not share:
        availability = None                           # not stated
    else:
        availability = []
        day_by_label = {label.lower(): code for code, label in F.DAYS}
        for code, label in F.PERIODS:
            for day in _split(row.get(F.grid_col(F.S_AVAILABILITY, label), "")):
                d = day_by_label.get(day[:3].lower())
                if d is None:
                    p.append(f"availability: unknown day '{day}'")
                else:
                    availability.append(f"{d}-{code}")

    projects = []
    for line_text in (row.get(F.S_PROJECTS, "") or "").splitlines():
        if not line_text.strip():
            continue
        title, _, contribution = line_text.partition(" - ")
        projects.append({"title": title.strip()[:120], "summary": "", "contribution": contribution.strip()[:400]})

    profile_raw = {
        "year": _int(row.get(F.S_YEAR, ""), 1, 6, "year", p),
        "branch": row.get(F.S_BRANCH) or None,
        "skills": skills,
        "declared_absent": absent,
        "primary_roles": _split(row.get(F.S_PRIMARY_ROLES, ""))[:3],
        "secondary_roles": _split(row.get(F.S_SECONDARY_ROLES, ""))[:5],
        "interests": _split(row.get(F.S_INTERESTS, ""))[:15],
        "projects": projects[:8],
        "availability": availability,
        "weekly_hours": _int(row.get(F.S_HOURS, ""), 1, 40, "hours", p),
        "work_mode": _mode(row.get(F.S_MODE, "")),
        "visible": _yes(row.get(F.S_VISIBLE, "")),
    }
    try:
        profile = ProfileIn(**profile_raw)
    except ValidationError as exc:
        p.extend(_pydantic_problems(exc))
        return out
    if p:
        return out
    out.record = {
        "email": email,
        "display_name": (row.get(F.S_NAME) or "").strip()[:60] or None,
        "college": (row.get(F.S_COLLEGE) or "").strip() or None,
        "consent": {"participate": True, "research_use": _yes(row.get(F.CONSENT_RESEARCH, "")),
                    "contact": _yes(row.get(F.CONSENT_CONTACT, ""))},
        "profile_in": profile,
        "source": source,
        "submitted_at": row.get(F.TIMESTAMP) or None,
        "import_notes": list(out.notes),
    }
    return out


# ---------------------------------------------------------------------------
# Team requirement form
# ---------------------------------------------------------------------------

def parse_team_row(row: dict[str, str], line: int, source: str = "google_form") -> ParsedRow:
    out = ParsedRow(line)
    p = out.problems
    email = _email(row)
    if not email or "@" not in email:
        p.append("missing or invalid e-mail")
    if not _yes(row.get(F.CONSENT_PARTICIPATE, "")):
        p.append("no consent to take part: row not stored")
        return out

    requirements, names = [], set()
    for s in F.FORM_SKILLS:
        imp = F.IMPORTANCE_OPTIONS.get(row.get(F.grid_col(F.T_IMPORTANCE, s), ""), 0)
        if imp == 0:
            continue
        lvl = _level(row.get(F.grid_col(F.T_LEVEL, s), "")) or 2
        requirements.append({"skill": s, "importance": imp, "desired_proficiency": lvl, "mandatory": False})
        names.add(s.lower())
    notes = out.notes
    other = row.get(F.T_OTHER_REQUIREMENTS, "") or ""
    for m in _TRIPLE.finditer(other):
        if m.group(1).strip().lower() not in names:
            requirements.append({"skill": m.group(1).strip(), "importance": int(m.group(2)),
                                 "desired_proficiency": int(m.group(3)), "mandatory": False})
            names.add(m.group(1).strip().lower())
    for item in _split(_TRIPLE.sub(" ", other)):
        name = item.split(":")[0].strip()
        if name.lower().strip(".") in _NOT_AN_ANSWER or name.lower() in names:
            continue
        if len(name) > 40:
            notes.append(f"other required skills: ignored '{name[:60]}' (not a skill name)")
            continue
        requirements.append({"skill": name, "importance": 1, "desired_proficiency": 2, "mandatory": False})
        names.add(name.lower())
        notes.append(f"other required skills: '{name}' had no importance/level; added as Useful, level 2")
    for m in _split(row.get(F.T_MANDATORY, "")):
        hit = [r for r in requirements if r["skill"].lower() == m.lower()]
        if hit:
            hit[0]["mandatory"] = True
            hit[0]["importance"] = max(hit[0]["importance"], 3)
        else:
            lvl = _level(row.get(F.grid_col(F.T_LEVEL, m), "")) or 2
            requirements.append({"skill": m, "importance": 3, "desired_proficiency": lvl, "mandatory": True})
            names.add(m.lower())
            notes.append(f"mandatory skill '{m}' was not rated; added as Essential, level {lvl}")
    if len(requirements) > MAX_REQUIREMENTS:
        order = sorted(range(len(requirements)),
                       key=lambda i: (not requirements[i]["mandatory"], -requirements[i]["importance"],
                                      -requirements[i]["desired_proficiency"], i))[:MAX_REQUIREMENTS]
        keep = set(order)
        dropped = [requirements[i]["skill"] for i in range(len(requirements)) if i not in keep]
        requirements = [requirements[i] for i in sorted(keep)]
        notes.append(f"requirements: {MAX_REQUIREMENTS + len(dropped)} skills were rated; kept the "
                     f"{MAX_REQUIREMENTS} most important (mandatory first); dropped {', '.join(dropped)}")
    title = (row.get(F.T_TITLE) or "").strip()
    description = (row.get(F.T_DESCRIPTION) or "").strip()
    if len(description) < 20 and title and requirements:
        top = [r["skill"] for r in sorted(requirements, key=lambda r: -r["importance"])[:5]]
        kind = (row.get(F.T_TYPE) or "team").strip()
        description = (f"{title}. {description} " if description else f"{title}. ") + \
            f"{kind} project needing {', '.join(top)}."
        notes.append("description was missing or very short; built from the title, type and top required skills")

    sync = _yes(row.get(F.T_SYNC, ""))
    years = [int(y) for y in _split(row.get(F.T_YEARS, "")) if y.isdigit()]
    members = [e.lower() for e in _split(row.get(F.T_MEMBERS, "")) if "@" in e]
    project_raw = {
        "title": title,
        "description": description,
        "opportunity_type": F.TYPES.get(row.get(F.T_TYPE, ""), "other"),
        "event_key": (row.get(F.T_EVENT) or "").strip().lower() or None,
        "requirements": requirements,
        "target_size": _int(row.get(F.T_TARGET, ""), 2, 12, "target team size", p) or 0,
        "creator_role": (row.get(F.T_OWNER_ROLE) or "").strip() or None,
        "vacant_roles": _split(row.get(F.T_VACANT, ""))[:8],
        "allowed_years": years or None,
        "role_mandatory": _yes(row.get(F.T_ROLE_MANDATORY, "")),
        "synchronous": sync,
        "min_shared_slots": (_int(row.get(F.T_MIN_SLOTS, ""), 1, 21, "minimum shared slots", p) or 1) if sync else 0,
        "availability_mandatory": sync and _yes(row.get(F.T_SLOTS_MANDATORY, "")),
        "weekly_hours": _int(row.get(F.T_HOURS, ""), 1, 40, "hours", p),
        "work_mode": _mode(row.get(F.T_MODE, "")),
        "unverifiable_policy": F.UNVERIFIED_OPTIONS.get(row.get(F.T_UNVERIFIED, ""), "exclude"),
        "visibility": "public",
    }
    if not project_raw["target_size"]:
        p.append("target team size is missing")
    if not requirements:
        p.append("no required skills were rated")
    if 1 + len(members) >= (project_raw["target_size"] or 0) and project_raw["target_size"]:
        p.append("the team is already full (members + you >= target size)")
    if p:
        return out
    try:
        project = ProjectIn(**project_raw)
    except ValidationError as exc:
        p.extend(_pydantic_problems(exc))
        return out
    if p:
        return out
    out.record = {
        "contact_email": email,
        "member_emails": sorted(set(members) - {email}),
        "college": (row.get(F.T_COLLEGE) or "").strip() or None,
        "consent": {"participate": True, "research_use": _yes(row.get(F.CONSENT_RESEARCH, ""))},
        "project_in": project,
        "source": source,
        "submitted_at": row.get(F.TIMESTAMP) or None,
        "import_notes": list(out.notes),
    }
    return out


def parse_csv(text: str, kind: str) -> list[ParsedRow]:
    parse = parse_student_row if kind == "student" else parse_team_row
    return [parse(row, i + 2) for i, row in enumerate(read_csv(text))]  # line 1 is the header
