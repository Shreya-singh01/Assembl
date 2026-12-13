from app.intake import form_spec as F
from app.intake.google_form import parse_student_row, parse_team_row
from app.intake.sample import student_csv, team_csv
from app.intake.google_form import parse_csv


def _student(**extra):
    row = {F.EMAIL_AUTO: "Asha@College.edu", F.CONSENT_PARTICIPATE: F.YES, F.CONSENT_RESEARCH: F.YES,
           F.S_NAME: "Asha", F.S_COLLEGE: "IGDTUW", F.S_YEAR: "3", F.S_BRANCH: "AI-DS",
           F.grid_col(F.S_SKILLS, "React"): "3 - Several projects / could lead",
           F.grid_col(F.S_SKILLS, "Node.js"): "Don't have it",
           F.S_OTHER_SKILLS: "nodejs:2, Godot:1",
           F.S_PRIMARY_ROLES: "Frontend", F.S_SHARE_AVAILABILITY: F.SHARE_YES,
           F.grid_col(F.S_AVAILABILITY, "Evening"): "Mon, Wed", F.S_HOURS: "10", F.S_MODE: "Hybrid (either)"}
    row.update(extra)
    return parse_student_row(row, 2)


def test_student_row_maps_every_field():
    r = _student()
    assert r.problems == [] and r.record["email"] == "asha@college.edu"
    prof = r.record["profile_in"]
    labels = {s.label: s.proficiency for s in prof.skills}
    assert labels == {"React": 3, "nodejs": 2, "Godot": 1}  # aliases are normalised later by the store
    assert prof.declared_absent == ["Node.js"]
    assert prof.availability == ["mon-eve", "wed-eve"]
    assert prof.work_mode == "hybrid" and prof.weekly_hours == 10 and prof.year == 3


def test_unknown_vs_absent_vs_not_stated():
    r = _student(**{F.S_SHARE_AVAILABILITY: F.SHARE_NO})
    assert r.record["profile_in"].availability is None            # prefer not to say -> not stated
    r = _student(**{F.grid_col(F.S_AVAILABILITY, "Evening"): ""})
    assert r.record["profile_in"].availability == []               # shared, but no slots -> stated none
    assert "Python" not in {s.label for s in r.record["profile_in"].skills}  # blank row -> not stated


def test_rows_without_consent_are_never_stored():
    r = _student(**{F.CONSENT_PARTICIPATE: ""})
    assert r.record is None and "no consent" in r.problems[0]


def test_invalid_values_are_reported_not_guessed():
    r = _student(**{F.S_HOURS: "200", F.S_OTHER_SKILLS: "Godot", F.grid_col(F.S_SKILLS, "Python"): "expert"})
    assert r.record is None
    text = " ".join(r.problems)
    assert "hours" in text and "Python" in text


def test_usable_but_nonstandard_answers_are_kept_with_notes():
    r = _student(**{F.S_OTHER_SKILLS: "Godot:2 Rust:1, communication skill, N/A"})
    assert r.problems == [] and r.record
    labels = {s.label: s.proficiency for s in r.record["profile_in"].skills}
    assert labels["Godot"] == 2 and labels["Rust"] == 1          # space-separated pairs are understood
    assert any("communication skill" in n for n in r.notes)      # free text is ignored, and reported
    assert not any("N/A" in n for n in r.notes)                 # non-answers are dropped silently
    assert r.record["import_notes"] == r.notes


def test_team_mandatory_without_rating_and_too_many_requirements():
    row = {F.EMAIL_AUTO: "lead@college.edu", F.CONSENT_PARTICIPATE: F.YES, F.T_TITLE: "Campus app",
           F.T_DESCRIPTION: "", F.T_TYPE: "Hackathon", F.T_TARGET: "4", F.T_MANDATORY: "Figma",
           F.T_OTHER_REQUIREMENTS: "Godot:2:3 Unity:1:2, svelte, CSS",
           **{F.grid_col(F.T_IMPORTANCE, s): "Useful" for s in F.FORM_SKILLS[:25]}}
    r = parse_team_row(row, 2)
    assert r.problems == [], r.problems
    reqs = {q.skill: q for q in r.record["project_in"].requirements}
    assert len(reqs) == 20
    assert reqs["Figma"].mandatory and reqs["Figma"].importance == 3          # mandatory -> essential, kept first
    assert "Godot" in reqs and reqs["Godot"].importance == 2                  # kept ahead of Useful ones
    assert r.record["project_in"].description.startswith("Campus app.")
    text = " ".join(r.notes)
    assert "Figma" in text and "kept the 20" in text and "description" in text and "'svelte'" in text and "CSS' had" not in text


def test_team_without_target_size_is_rejected_clearly():
    row = {F.EMAIL_AUTO: "lead@college.edu", F.CONSENT_PARTICIPATE: F.YES, F.T_TITLE: "Campus app",
           F.T_DESCRIPTION: "A campus app for events, clubs and notices.",
           F.grid_col(F.T_IMPORTANCE, "React"): "Useful"}
    assert parse_team_row(row, 2).problems == ["target team size is missing"]


def test_team_row():
    row = {F.EMAIL_AUTO: "lead@college.edu", F.CONSENT_PARTICIPATE: F.YES, F.CONSENT_RESEARCH: F.YES,
           F.T_TITLE: "Campus app", F.T_DESCRIPTION: "A campus app for events, clubs and notices.",
           F.T_TYPE: "Hackathon", F.T_MEMBERS: "mate@college.edu\nlead@college.edu",
           F.grid_col(F.T_IMPORTANCE, "React"): "Important", F.grid_col(F.T_LEVEL, "React"): "3 - Several projects / could lead",
           F.grid_col(F.T_IMPORTANCE, "Node.js"): "Essential",
           F.T_OTHER_REQUIREMENTS: "Godot:1:2", F.T_MANDATORY: "Node.js", F.T_TARGET: "4",
           F.T_VACANT: "Backend", F.T_SYNC: F.YES, F.T_MIN_SLOTS: "2", F.T_MODE: "Online"}
    r = parse_team_row(row, 2)
    assert r.problems == []
    proj = r.record["project_in"]
    reqs = {q.skill: (q.importance, q.desired_proficiency, q.mandatory) for q in proj.requirements}
    assert reqs == {"React": (2, 3, False), "Node.js": (3, 2, True), "Godot": (1, 2, False)}
    assert proj.synchronous and proj.min_shared_slots == 2 and proj.work_mode == "online"
    assert r.record["member_emails"] == ["mate@college.edu"]  # the respondent is not listed twice


def test_team_already_full_is_rejected():
    row = {F.EMAIL_AUTO: "lead@college.edu", F.CONSENT_PARTICIPATE: F.YES, F.T_TITLE: "Full team",
           F.T_DESCRIPTION: "A project whose team is already complete.", F.T_MEMBERS: "a@c.edu, b@c.edu, c@c.edu",
           F.grid_col(F.T_IMPORTANCE, "React"): "Useful", F.T_TARGET: "4"}
    assert "already full" in " ".join(parse_team_row(row, 2).problems)


def test_generated_sample_csvs_parse_cleanly():
    assert all(r.record for r in parse_csv(student_csv(25), "student"))
    assert all(r.record for r in parse_csv(team_csv(25, 5), "team"))


def test_college_spellings_match():
    from app.intake.scenarios import college_key

    same = ["IGDTUW", "Igdtuw", "Indira Gandhi Delhi Technical University For Women",
            "Indira Gandhi Delhi technical University for women"]
    assert {college_key(n) for n in same} == {"igdtuw"}
    assert college_key("MAHARAJA SURAJMAL INSTITUTE OF TECHNOLOGY") == college_key("msit")
    assert college_key("Usict") != college_key("IGDTUW")
