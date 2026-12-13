"""Real-data intake: Google Form CSV import now, the in-app public form later.

Both paths validate with the same schemas as the app (ProfileIn / ProjectIn),
normalise skills with the same alias table, and write to the same collections
(`intake_students`, `intake_teams`). Intake data is used for research scenarios
only; it is never turned into an account automatically.
"""
