"""Generate Google-Form-shaped CSVs from SYNTHETIC students (for testing the importer).

Every e-mail is at demo.assembl.example. Never import these into the pilot database
as if they were real responses.
"""

from __future__ import annotations

import csv
import io
import random

from app.research.synthetic import BASE_PROJECTS
from app.synthdata import DEMO_DOMAIN
from app.synthdata.people import make_students

from . import form_spec as F

_LEVEL_LABEL = {i + 1: label for i, label in enumerate(F.PROFICIENCY_OPTIONS[:4])}
_MODE_LABEL = {v: k for k, v in F.MODES.items()}
_IMPORTANCE_LABEL = {v: k for k, v in F.IMPORTANCE_OPTIONS.items()}


def _csv(columns: list[str], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns)
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in columns})
    return buf.getvalue()


def student_csv(n: int = 30, seed: int = 3, college: str = "Demo College") -> str:
    rows = []
    for s in make_students(n, seed):
        p = s.profile
        row = {F.TIMESTAMP: "2026/12/04 10:00:00", F.EMAIL_AUTO: f"{s.handle}@{DEMO_DOMAIN}",
               F.CONSENT_PARTICIPATE: F.YES, F.CONSENT_RESEARCH: F.YES, F.CONSENT_CONTACT: F.NO,
               F.S_NAME: f"{s.first} (demo)", F.S_COLLEGE: college, F.S_YEAR: str(p["year"] or "Prefer not to say"),
               F.S_BRANCH: p["branch"] or ""}
        others = []
        for skill, level in s.canonical_skills.items():
            if skill in F.FORM_SKILLS:
                row[F.grid_col(F.S_SKILLS, skill)] = _LEVEL_LABEL[level]
            else:
                others.append(f"{skill}:{level}")
        for skill in p["declared_absent"]:
            if skill in F.FORM_SKILLS:
                row[F.grid_col(F.S_SKILLS, skill)] = "Don't have it"
        row[F.S_OTHER_SKILLS] = ", ".join(others)
        row[F.S_PRIMARY_ROLES] = ", ".join(p["primary_roles"])
        row[F.S_SECONDARY_ROLES] = ", ".join(p["secondary_roles"])
        row[F.S_INTERESTS] = ", ".join(p["interests"])
        row[F.S_PROJECTS] = "\n".join(f"{pr['title']} - {pr['contribution']}" for pr in p["projects"])
        if p["availability"] is None:
            row[F.S_SHARE_AVAILABILITY] = F.SHARE_NO
        else:
            row[F.S_SHARE_AVAILABILITY] = F.SHARE_YES
            for code, label in F.PERIODS:
                days = [dl for dc, dl in F.DAYS if f"{dc}-{code}" in p["availability"]]
                row[F.grid_col(F.S_AVAILABILITY, label)] = ", ".join(days)
        row[F.S_HOURS] = str(p["weekly_hours"] or "")
        row[F.S_MODE] = _MODE_LABEL.get(p["work_mode"], F.NOT_SURE)
        row[F.S_VISIBLE] = F.YES if p["visible"] else F.NO
        rows.append(row)
    return _csv(F.STUDENT_COLUMNS, rows)


def team_csv(n_students: int = 30, n_teams: int = 6, seed: int = 3, college: str = "Demo College") -> str:
    rng = random.Random(seed)
    students = [s for s in make_students(n_students, seed) if s.canonical_skills]
    rows = []
    for t in range(n_teams):
        owner, mate = students[2 * t], students[2 * t + 1]
        bp = BASE_PROJECTS[t % len(BASE_PROJECTS)]
        row = {F.TIMESTAMP: "2026/12/04 11:00:00", F.EMAIL_AUTO: f"{owner.handle}@{DEMO_DOMAIN}",
               F.CONSENT_PARTICIPATE: F.YES, F.CONSENT_RESEARCH: F.YES,
               F.T_TITLE: f"{bp['title']} (demo)", F.T_DESCRIPTION: bp["description"],
               F.T_TYPE: rng.choice(list(F.TYPES)), F.T_EVENT: "", F.T_COLLEGE: college,
               F.T_MEMBERS: f"{mate.handle}@{DEMO_DOMAIN}",
               F.T_OWNER_ROLE: (owner.primary_roles or [""])[0]}
        others = []
        for skill, importance, level in bp["requirements"]:
            if skill in F.FORM_SKILLS:
                row[F.grid_col(F.T_IMPORTANCE, skill)] = _IMPORTANCE_LABEL[importance]
                row[F.grid_col(F.T_LEVEL, skill)] = _LEVEL_LABEL[level]
            else:
                others.append(f"{skill}:{importance}:{level}")
        row[F.T_OTHER_REQUIREMENTS] = ", ".join(others)
        row[F.T_TARGET] = "4"
        row[F.T_VACANT] = ", ".join(bp["roles"])
        row[F.T_SYNC] = F.YES if t % 2 else F.NO
        row[F.T_MIN_SLOTS] = "2" if t % 2 else ""
        row[F.T_HOURS] = "10"
        row[F.T_MODE] = "Hybrid (either)"
        row[F.T_UNVERIFIED] = "Don't show them"
        rows.append(row)
    return _csv(F.TEAM_COLUMNS, rows)
