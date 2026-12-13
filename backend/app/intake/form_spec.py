"""The single source of truth for the two Google Forms (paper Section 4.1).

Question titles and option labels here must match the Google Form exactly:
the CSV importer reads columns by these titles, and docs/data-collection.md is
written from this file. Google Sheets exports a grid question as one column per
row, titled "<question> [<row>]".
"""

from __future__ import annotations

# ---- shared -------------------------------------------------------------------
TIMESTAMP = "Timestamp"
EMAIL_AUTO = "Email Address"          # Google's "collect e-mail addresses" setting
EMAIL_MANUAL = "Email"                # or a required short-answer question
YES, NO = "Yes", "No"

CONSENT_PARTICIPATE = "I agree to take part in the Assembl study (required)"
CONSENT_RESEARCH = "My anonymised responses may be used in research evaluations"
CONSENT_CONTACT = "You may contact me about the next stage of the study"

# Rows of the skill grids: the most common canonical skills. Anything else goes in
# the free-text "Other ..." question.
FORM_SKILLS = [
    "Python", "Java", "C++", "JavaScript", "TypeScript", "HTML", "CSS", "React", "Next.js", "Node.js",
    "Django", "Flask", "FastAPI", "REST API Development", "SQL", "PostgreSQL", "MongoDB", "Firebase",
    "Flutter", "Android Development", "Machine Learning", "Deep Learning", "Natural Language Processing",
    "Computer Vision", "Data Analysis", "Data Visualization", "Docker", "AWS", "Git", "Arduino",
    "Embedded Systems", "Figma", "UI Design", "UX Research", "Public Speaking", "Technical Writing",
    "Research Writing", "Market Research", "Project Management",
]
ROLES = ["Frontend", "Backend", "Full-stack", "ML", "Data", "Designer", "Mobile", "DevOps", "Presenter",
         "Researcher", "Hardware", "Product", "Writer"]
DAYS = [("mon", "Mon"), ("tue", "Tue"), ("wed", "Wed"), ("thu", "Thu"), ("fri", "Fri"), ("sat", "Sat"), ("sun", "Sun")]
PERIODS = [("am", "Morning"), ("pm", "Afternoon"), ("eve", "Evening")]
MODES = {"Online": "online", "In person": "offline", "Hybrid (either)": "hybrid"}
NOT_SURE = "Not sure"

# ---- student profile form ------------------------------------------------------
S_NAME = "Display name"
S_COLLEGE = "College"
S_YEAR = "Year of study"
S_YEAR_OPTIONS = ["1", "2", "3", "4", "5", "6", "Prefer not to say"]
S_BRANCH = "Branch / department"
S_SKILLS = "Your skills"   # grid: rows FORM_SKILLS, columns PROFICIENCY_OPTIONS
PROFICIENCY_OPTIONS = ["1 - Learning / tutorial level", "2 - Used in one project",
                       "3 - Several projects / could lead", "4 - Advanced, can guide others", "Don't have it"]
S_OTHER_SKILLS = "Other skills (format: skill:level, skill:level)"
S_PRIMARY_ROLES = "Primary roles you prefer (up to 3)"
S_SECONDARY_ROLES = "Secondary roles you would also take"
S_INTERESTS = "Domain interests (comma-separated)"
S_PROJECTS = "Previous projects (one per line: title - what you did)"
S_AVAILABILITY = "When are you usually free each week?"   # checkbox grid: rows PERIODS, columns days
S_SHARE_AVAILABILITY = "Share your weekly availability?"
SHARE_YES, SHARE_NO = "Yes (use the grid above)", "Prefer not to say"
S_HOURS = "Expected hours per week on a team project (1-40)"
S_MODE = "Preferred working mode"
S_VISIBLE = "Show my profile to teams looking for members (when the app opens)"

# ---- team requirement form -------------------------------------------------------
T_TITLE = "Project title"
T_DESCRIPTION = "Project description (what you are building, for which event or course)"
T_TYPE = "Opportunity type"
TYPES = {"Hackathon": "hackathon", "Academic project": "academic", "Research": "research",
         "Startup / innovation": "startup", "Competition": "competition", "Other": "other"}
T_EVENT = "Event name, if any (e.g. SIH 2026)"
T_COLLEGE = S_COLLEGE
T_MEMBERS = "E-mails of your current teammates (not yourself), one per line"
T_OWNER_ROLE = "Your own role in the team"
T_IMPORTANCE = "How important is each skill to the project?"   # grid: rows FORM_SKILLS
IMPORTANCE_OPTIONS = {"Not needed": 0, "Useful": 1, "Important": 2, "Essential": 3}
T_LEVEL = "Desired level for each needed skill"                  # grid: rows FORM_SKILLS, PROFICIENCY_OPTIONS[:4]
T_OTHER_REQUIREMENTS = "Other required skills (format: skill:importance 1-3:level 1-4, ...)"
T_MANDATORY = "Skills every new member MUST have at the desired level (leave empty for none)"
T_TARGET = "Target team size, including you"
T_VACANT = "Roles you still need"
T_YEARS = "Allowed years of study (leave empty for no restriction)"
T_ROLE_MANDATORY = "Must new members prefer one of the vacant roles?"
T_SYNC = "Does the team meet at fixed times each week?"
T_MIN_SLOTS = "Minimum shared weekly slots with a new member (if you meet at fixed times)"
T_SLOTS_MANDATORY = "Is that minimum mandatory?"
T_HOURS = "Expected hours per week per member (1-40)"
T_MODE = "Team's working mode"
T_UNVERIFIED = "If a candidate leaves a field blank that a mandatory rule needs"
UNVERIFIED_OPTIONS = {"Don't show them": "exclude", "Show them, flagged": "include"}


def grid_col(question: str, row: str) -> str:
    return f"{question} [{row}]"


STUDENT_COLUMNS = [TIMESTAMP, EMAIL_AUTO, CONSENT_PARTICIPATE, CONSENT_RESEARCH, CONSENT_CONTACT, S_NAME, S_COLLEGE,
                   S_YEAR, S_BRANCH, *[grid_col(S_SKILLS, s) for s in FORM_SKILLS], S_OTHER_SKILLS, S_PRIMARY_ROLES,
                   S_SECONDARY_ROLES, S_INTERESTS, S_PROJECTS, *[grid_col(S_AVAILABILITY, p) for _, p in PERIODS],
                   S_SHARE_AVAILABILITY, S_HOURS, S_MODE, S_VISIBLE]
TEAM_COLUMNS = [TIMESTAMP, EMAIL_AUTO, CONSENT_PARTICIPATE, CONSENT_RESEARCH, T_TITLE, T_DESCRIPTION, T_TYPE, T_EVENT,
                T_COLLEGE, T_MEMBERS, T_OWNER_ROLE, *[grid_col(T_IMPORTANCE, s) for s in FORM_SKILLS],
                *[grid_col(T_LEVEL, s) for s in FORM_SKILLS], T_OTHER_REQUIREMENTS, T_MANDATORY, T_TARGET, T_VACANT,
                T_YEARS, T_ROLE_MANDATORY, T_SYNC, T_MIN_SLOTS, T_SLOTS_MANDATORY, T_HOURS, T_MODE, T_UNVERIFIED]
