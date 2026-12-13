import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../api/client";
import type { Skill, Vocabulary, WorkMode } from "../api/types";
import { Button } from "../components/ui/Button";
import { Alert, LoadState } from "../components/ui/Feedback";
import { Field, TagInput, Toggle } from "../components/ui/Form";
import { Card, PageHeader } from "../components/ui/Display";
import { useAsync } from "../hooks/useAsync";
import { AvailabilityGrid } from "../features/profiles/AvailabilityGrid";
import { SkillEditor } from "../features/profiles/SkillEditor";

/** Public study sign-up (no account). Same fields and rules as the Google Form;
 *  answers go to the research collection, never to an app account. */
export function JoinStudyPage() {
  const status = useAsync(() => api.get<{ open: boolean }>("/intake/status"), []);
  const vocab = useAsync(() => api.get<Vocabulary>("/profiles/vocabulary"), []);
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [college, setCollege] = useState("");
  const [year, setYear] = useState<number | null>(null);
  const [branch, setBranch] = useState("");
  const [skills, setSkills] = useState<Skill[]>([]);
  const [absent, setAbsent] = useState<string[]>([]);
  const [primary, setPrimary] = useState<string[]>([]);
  const [secondary, setSecondary] = useState<string[]>([]);
  const [interests, setInterests] = useState<string[]>([]);
  const [availability, setAvailability] = useState<string[] | null>(null);
  const [hours, setHours] = useState<number | null>(null);
  const [mode, setMode] = useState<WorkMode | null>(null);
  const [participate, setParticipate] = useState(false);
  const [research, setResearch] = useState(false);
  const [contact, setContact] = useState(false);
  const [website, setWebsite] = useState(""); // honeypot, hidden from people
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  if (status.data && !status.data.open) {
    return (
      <div className="mx-auto max-w-xl py-10">
        <PageHeader title="Join the study" subtitle="The study form is not open at the moment." />
        <Link to="/" className="text-brand-700 underline">Back to the home page</Link>
      </div>
    );
  }
  if (!vocab.data || !status.data) return <LoadState loading={vocab.loading || status.loading} error={vocab.error ?? status.error} onRetry={vocab.reload} />;

  if (done) {
    return (
      <div className="mx-auto max-w-xl py-10">
        <Alert tone="success" title="Thank you — your answers were saved">
          Submitting again with the same e-mail replaces your earlier answers. To withdraw, e-mail the study team and everything you submitted is deleted.
        </Alert>
      </div>
    );
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!participate) {
      setError("Please confirm that you agree to take part.");
      return;
    }
    setBusy(true);
    try {
      await api.post("/intake/student", {
        email, display_name: name, college, website,
        consent: { participate, research_use: research, contact },
        profile: {
          year, branch: branch || null,
          skills: skills.filter((s) => s.label.trim()).map(({ label, proficiency, kind }) => ({ label, proficiency, kind })),
          declared_absent: absent, primary_roles: primary, secondary_roles: secondary, interests,
          availability, weekly_hours: hours, work_mode: mode,
        },
      });
      setDone(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="mx-auto max-w-3xl space-y-6 py-6" noValidate>
      <PageHeader
        title="Join the study"
        subtitle="A research study on how student teams choose new members. Takes about 8 minutes. Leave anything blank that you'd rather not share; blank answers are recorded as “not stated”, never guessed."
      />
      <Card className="space-y-3 p-4">
        <h2 className="font-semibold">Consent</h2>
        <Toggle checked={participate} onChange={setParticipate} label="I agree to take part (required)"
          description="Your answers are stored securely and used only for this study. Your e-mail is used only to link you to your team and is never shown or used for ranking." />
        <Toggle checked={research} onChange={setResearch} label="My anonymised answers may be used in research publications" />
        <Toggle checked={contact} onChange={setContact} label="You may contact me about the follow-up pilot" />
      </Card>
      <Card className="space-y-4 p-4">
        <h2 className="font-semibold">About you</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="College e-mail">{(id) => <input id={id} className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
          <Field label="Name">{(id) => <input id={id} className="input" maxLength={60} required value={name} onChange={(e) => setName(e.target.value)} />}</Field>
          <Field label="College">{(id) => <input id={id} className="input" maxLength={120} required value={college} onChange={(e) => setCollege(e.target.value)} />}</Field>
          <Field label="Year of study">
            {(id) => (
              <select id={id} className="input" value={year ?? ""} onChange={(e) => setYear(e.target.value ? Number(e.target.value) : null)}>
                <option value="">Not stated</option>
                {[1, 2, 3, 4, 5, 6].map((y) => <option key={y} value={y}>Year {y}</option>)}
              </select>
            )}
          </Field>
          <Field label="Branch / department">{(id) => <input id={id} className="input" maxLength={60} value={branch} onChange={(e) => setBranch(e.target.value)} />}</Field>
        </div>
        <div aria-hidden="true" className="hidden">
          <label>Website<input tabIndex={-1} autoComplete="off" value={website} onChange={(e) => setWebsite(e.target.value)} /></label>
        </div>
      </Card>
      <Card className="space-y-4 p-4">
        <h2 className="font-semibold">Skills and roles</h2>
        <SkillEditor value={skills} onChange={setSkills} vocabulary={vocab.data.skills} />
        <TagInput label="Skills I explicitly do not have (optional)" value={absent} onChange={setAbsent} suggestions={vocab.data.skills} max={40} />
        <TagInput label="Primary roles" value={primary} onChange={setPrimary} suggestions={vocab.data.roles} max={3} placeholder="e.g. Backend" />
        <TagInput label="Secondary roles" value={secondary} onChange={setSecondary} suggestions={vocab.data.roles} max={5} />
        <TagInput label="Domain interests" value={interests} onChange={setInterests} max={15} placeholder="e.g. fintech" />
      </Card>
      <Card className="space-y-4 p-4">
        <h2 className="font-semibold">Working together</h2>
        <AvailabilityGrid value={availability} onChange={setAvailability} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Expected hours per week" hint="1–40">
            {(id) => <input id={id} className="input" type="number" min={1} max={40} value={hours ?? ""} placeholder="Not stated"
              onChange={(e) => setHours(e.target.value ? Math.max(1, Math.min(40, Number(e.target.value))) : null)} />}
          </Field>
          <Field label="Preferred working mode">
            {(id) => (
              <select id={id} className="input" value={mode ?? ""} onChange={(e) => setMode((e.target.value || null) as WorkMode | null)}>
                <option value="">Not stated</option>
                <option value="online">Online</option>
                <option value="offline">In person</option>
                <option value="hybrid">Hybrid (either)</option>
              </select>
            )}
          </Field>
        </div>
      </Card>
      {error && <Alert tone="error">{error}</Alert>}
      <Button type="submit" busy={busy}>Submit</Button>
    </form>
  );
}
