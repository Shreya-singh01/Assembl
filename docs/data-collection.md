# Real data collection

How to collect real student and team data with Google Forms now, store it in MongoDB Atlas, and turn it into research scenarios. The in-app form at `/join-study` uses the same storage. Question titles **must match exactly**: the importer reads CSV columns by title. The source of truth is [backend/app/intake/form_spec.py](../backend/app/intake/form_spec.py).

> **Rule:** real responses go only into the database `assembl_pilot`. The CLI and the web form both refuse `assembl_demo`, which holds synthetic data.

## 1. Create the two Google Forms

In each form, open **Settings → Responses** and set **Collect email addresses = Verified**. Google then adds an `Email Address` column and checks the respondent's account. Prefer **Restrict to users in your organisation** if your college uses Google Workspace.

### Form A: Student profile

| # | Question title (exact) | Type | Options / notes |
|---|---|---|---|
| 1 | `I agree to take part in the Assembl study (required)` | Multiple choice, required | `Yes` (only option). Rows without it are never stored. |
| 2 | `My anonymised responses may be used in research evaluations` | Multiple choice | `Yes`, `No`. Only `Yes` rows enter research scenarios. |
| 3 | `You may contact me about the next stage of the study` | Multiple choice | `Yes`, `No` |
| 4 | `Display name` | Short answer | max 60 chars |
| 5 | `College` | Short answer | Candidate pools are built per college, so ask people to write it consistently, or use a dropdown. |
| 6 | `Year of study` | Dropdown | `1` … `6`, `Prefer not to say` |
| 7 | `Branch / department` | Short answer | |
| 8 | `Your skills` | **Multiple-choice grid** | **Rows:** the 39 skills in `FORM_SKILLS`. **Columns:** `1 - Learning / tutorial level`, `2 - Used in one project`, `3 - Several projects / could lead`, `4 - Advanced, can guide others`, `Don't have it`. Do **not** require a response in each row: a blank row means *not stated*, and `Don't have it` means *declared absent*. |
| 9 | `Other skills (format: skill:level, skill:level)` | Short answer | e.g. `Godot:2, Rust:1` |
| 10 | `Primary roles you prefer (up to 3)` | Checkboxes | Frontend, Backend, Full-stack, ML, Data, Designer, Mobile, DevOps, Presenter, Researcher, Hardware, Product, Writer. Set the response validation to *at most 3*. |
| 11 | `Secondary roles you would also take` | Checkboxes | same roles |
| 12 | `Domain interests (comma-separated)` | Short answer | |
| 13 | `Previous projects (one per line: title - what you did)` | Paragraph | |
| 14 | `When are you usually free each week?` | **Checkbox grid** | **Rows:** `Morning`, `Afternoon`, `Evening`. **Columns:** `Mon` … `Sun` |
| 15 | `Share your weekly availability?` | Multiple choice | `Yes (use the grid above)`, `Prefer not to say` (stored as *not stated*) |
| 16 | `Expected hours per week on a team project (1-40)` | Short answer | number validation 1–40 |
| 17 | `Preferred working mode` | Multiple choice | `Online`, `In person`, `Hybrid (either)`, `Not sure` |
| 18 | `Show my profile to teams looking for members (when the app opens)` | Multiple choice | `Yes`, `No` |

These are the 39 rows for the skill grid, in order:

> Python, Java, C++, JavaScript, TypeScript, HTML, CSS, React, Next.js, Node.js, Django, Flask, FastAPI, REST API Development, SQL, PostgreSQL, MongoDB, Firebase, Flutter, Android Development, Machine Learning, Deep Learning, Natural Language Processing, Computer Vision, Data Analysis, Data Visualization, Docker, AWS, Git, Arduino, Embedded Systems, Figma, UI Design, UX Research, Public Speaking, Technical Writing, Research Writing, Market Research, Project Management

### Form B: Team requirement (one per team, filled in by the team lead)

Use the same three consent questions as Form A, then:

| Question title (exact) | Type | Options / notes |
|---|---|---|
| `Project title` | Short answer | 3–120 chars |
| `Project description (what you are building, for which event or course)` | Paragraph | at least 20 chars |
| `Opportunity type` | Multiple choice | `Hackathon`, `Academic project`, `Research`, `Startup / innovation`, `Competition`, `Other` |
| `Event name, if any (e.g. SIH 2026)` | Short answer | |
| `College` | Short answer | |
| `E-mails of your current teammates (not yourself), one per line` | Paragraph | Teammates should also fill in Form A, so that team coverage reflects their skills. |
| `Your own role in the team` | Dropdown | the roles list |
| `How important is each skill to the project?` | Multiple-choice grid | **Rows:** the 39 skills. **Columns:** `Not needed`, `Useful`, `Important`, `Essential` |
| `Desired level for each needed skill` | Multiple-choice grid | **Rows:** the 39 skills. **Columns:** the four levels `1 - …` to `4 - …` (no `Don't have it`). The default is 2 if left blank. |
| `Other required skills (format: skill:importance 1-3:level 1-4, ...)` | Short answer | e.g. `Godot:2:3` |
| `Skills every new member MUST have at the desired level (leave empty for none)` | Checkboxes | the 39 skills |
| `Target team size, including you` | Short answer | 2–12 |
| `Roles you still need` | Checkboxes | the roles list |
| `Allowed years of study (leave empty for no restriction)` | Checkboxes | 1–6 |
| `Must new members prefer one of the vacant roles?` | Multiple choice | `Yes` / `No` |
| `Does the team meet at fixed times each week?` | Multiple choice | `Yes` / `No` |
| `Minimum shared weekly slots with a new member (if you meet at fixed times)` | Short answer | 0–21 |
| `Is that minimum mandatory?` | Multiple choice | `Yes` / `No` |
| `Expected hours per week per member (1-40)` | Short answer | |
| `Team's working mode` | Multiple choice | `Online`, `In person`, `Hybrid (either)`, `Not sure` |
| `If a candidate leaves a field blank that a mandatory rule needs` | Multiple choice | `Don't show them`, `Show them, flagged` |

**Tip:** the column order and titles of a correct CSV are shown in the synthetic samples:

```
cd backend
.venv\Scripts\python -m app.intake sample-csv --kind student --out ..\student_sample.csv
.venv\Scripts\python -m app.intake sample-csv --kind team --out ..\team_sample.csv
```

Compare them with your form's export before collecting real responses. You can also submit 2–3 test responses and run `import --dry-run`.

### Consent text (form description)

> This form is part of a student research project on how teams choose new members. Your answers are stored in a secured database and used only for this study. Your e-mail is used only to link you to your team; it is never shown to others or used for ranking. Research results use pseudonymous IDs, and names and e-mails are never published. You can withdraw at any time by e-mailing **<study e-mail>**, and everything you submitted will be deleted. Taking part is voluntary.

If your college requires ethics or IRB approval for student surveys, get it before you circulate the forms.

## 2. Import responses into Atlas

In Google Forms, open **Responses → Link to Sheets**. In the Sheet, choose **File → Download → CSV**. Then run:

```
cd backend
.venv\Scripts\python -m app.intake import --db assembl_pilot --kind student --csv path\to\students.csv --dry-run
.venv\Scripts\python -m app.intake import --db assembl_pilot --kind student --csv path\to\students.csv
.venv\Scripts\python -m app.intake import --db assembl_pilot --kind team    --csv path\to\teams.csv
.venv\Scripts\python -m app.intake summary --db assembl_pilot
```

- **Dry run:** `--dry-run` validates without writing. Every rejected row is listed with its line number and reason (for example, hours out of range or a malformed `skill:level`). Nothing is guessed.
- **Re-importing:** a full CSV is safe to re-import. Students are keyed by e-mail and teams by (contact e-mail, title); the latest answer wins, and earlier versions go to `history`.
- **Storage:** data goes to the `intake_students` and `intake_teams` collections in the database named by `--db`. It uses the connection in `backend/.env` (`MONGODB_URL`).
- **Withdrawal:** `python -m app.intake withdraw --db assembl_pilot --email someone@college.edu`

## 3. Build real research scenarios

```
.venv\Scripts\python -m app.intake scenarios --db assembl_pilot --out ..\research\scenarios\real --import-to-db --packets
```

Each team form becomes one scenario. The current team is the members resolved by e-mail. The candidate pool is every other consenting student of the same college.

- **Pseudonymous ids:** e-mails and names are replaced by ids salted per database, so they are stable across exports but not reversible.
- **Provenance:** scenarios are marked `provenance: "real"`.
- **Warnings:** you get a warning for teams whose members never filled in Form A, and for pools that are too small.
- **Output files:** `research/scenarios/real/` is git-ignored, so do not commit it.
- **`--packets`:** builds blind rating packets, so raters can rate in the app's Research section (run locally against `assembl_pilot`).

**Offline ratings.** For raters without the app, use a CSV with the columns `rater_email, scenario_id, candidate_label, rating`, where ratings are 0–3. Import it with:

```
.venv\Scripts\python -m app.intake ratings --db assembl_pilot --csv ratings.csv
```

Then run the normal evaluation against `assembl_pilot` (see [research/README.md](../research/README.md)).

## 4. In-app form (after deployment)

The `/join-study` page is the student form inside the app. It needs no account and posts to `POST /api/v1/intake/student`; a team endpoint, `POST /api/v1/intake/team`, also exists. It is **off by default**. To enable it, set:

```
MONGODB_DB=assembl_pilot
INTAKE_ENABLED=true
INTAKE_RATE_LIMIT=10      # submissions per IP per hour
```

- **Same storage:** submissions go through the same validation and storage as the CSV importer (`source: "web_form"`).
- **Never on the demo data:** the form is never served when `MONGODB_DB=assembl_demo`.
- **Abuse controls:** a hidden honeypot field drops bot submissions, and the rate limit applies per IP.
- **Unverified e-mail:** the web form does **not** verify e-mail, unlike a Google Form with *Verified* e-mails. Intake answers are therefore used only for research and are never imported into an app account.

## 5. Mixing real and synthetic data (when responses are few)

Real responses always stay in `assembl_pilot`, and every record stays labelled real or synthetic.

**Research: hybrid scenarios**

```
.venv\Scripts\python -m app.intake hybrid --db assembl_pilot --out ..\research\scenarios\hybrid --pool-size 30 --into-synthetic ..\research\scenarios\synthetic
```

- **Real team + mixed pool.** Each real team keeps its real members and real same-college candidates. Its pool is then topped up to 30 with synthetic candidates (ids `synth-*`).
- **Synthetic team + real candidates.** Every consenting real student is added to the candidate pool of each of the 60 synthetic scenarios, so a few real profiles take part in many rankings.
- **Labels.** Every person is labelled in `team_origin` / `candidate_origin`.
- **Pseudonyms only.** Real people appear only under salted pseudonyms; names and e-mails are never included.
- **Git.** The output folder is git-ignored.

Evaluate as usual, for example `python -m app.research.cli joint --scenarios ../research/scenarios/hybrid --out ../research/reports`. When the data is hybrid, the research CLI also writes:

- **`real_only.json`:** the same evaluation restricted to the real candidates. Run `evaluate` with `--real-only` for the rating-based evaluation.
- **`origin_check.json`:** the real candidates' share of the top 5 compared with their share of the pool. A clearly negative difference means sparse real profiles are ranked below the cleaner synthetic ones. Report this as a limitation.

Report hybrid results as hybrid. Only the real-only numbers describe real students.

**Live demo: real respondents next to synthetic students**

```
set MONGODB_DB=assembl_pilot
.venv\Scripts\python -m app.synthdata load                     (once: the synthetic base, tagged as demo)
.venv\Scripts\python -m app.intake publish-demo --db assembl_pilot
```

Then start the app with `MONGODB_DB=assembl_pilot` in `backend/.env`.

- **Who is published.** Only respondents who agreed to take part *and* answered "Show my profile to teams = Yes". They appear under the name they gave, with a "Study participant" badge.
- **What they can't do yet.** They have no password, so they can't sign in. Inviting or messaging them returns a clear message.
- **E-mails stay hidden.** E-mails are never shown.
- **Re-running is safe.** Running `publish-demo` again updates the existing profiles.
- **Withdrawal.** `withdraw` removes the respondent's demo profile too.
- **Real teams stay research-only.** Their owners can't sign in to manage a project.

## 6. Field experiment (C1) settings

To run the explainable-nudge experiment during the live pilot, set:

```
MONGODB_DB=assembl_pilot
EXPERIMENT_ENABLED=true
EXPERIMENT_DB=assembl_pilot
```

- **Arms:** each project is assigned to an arm by hash, either `explained` or `ranked_only`. Both arms see the same ranking; `ranked_only` hides the scores and reasons.
- **Logging:** impressions and invitation snapshots are logged.
- **Analysis:** run `python -m app.research.cli nudge --out ../research/reports/nudge` (add `--simulate` to test the pipeline on synthetic logs).
- **Sample size:** aim for at least 15 projects per arm.
