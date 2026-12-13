import { useState, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, errorMessage } from "../../api/client";
import type { Conversation, PublicProfile } from "../../api/types";
import { useAuth } from "../../app/AuthContext";
import { Button } from "../../components/ui/Button";
import { Alert, LoadState } from "../../components/ui/Feedback";
import { Card } from "../../components/ui/Display";
import { useAsync } from "../../hooks/useAsync";

// Same scale students pick from in the skill editor.
const PROFICIENCY: Record<number, string> = {
  1: "Learning",
  2: "Used in one project",
  3: "Used in several projects",
  4: "Advanced, can guide others",
};

const WORK_MODE: Record<string, string> = { online: "Online", offline: "In person", hybrid: "Hybrid (online or in person)" };

const initials = (name: string) =>
  name
    .replace(/\(.*?\)/g, "")
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("") || "?";

const hostOf = (url: string) => {
  try {
    return new URL(url).host.replace(/^www\./, "") + new URL(url).pathname.replace(/\/$/, "");
  } catch {
    return url;
  }
};

function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <Card className="p-5">
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="text-base font-semibold">{title}</h2>
        {aside && <span className="text-xs text-ink-faint">{aside}</span>}
      </div>
      {children}
    </Card>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="text-sm text-ink-faint">{children}</p>;
}

/** Four segments, filled up to the self-reported level, with the level spelled out. */
function Level({ value }: { value: number }) {
  return (
    <span className="flex items-center gap-3">
      <span className="hidden text-xs text-ink-soft sm:inline">{PROFICIENCY[value] ?? `Level ${value}`}</span>
      <span className="flex gap-1" role="img" aria-label={`Level ${value} of 4: ${PROFICIENCY[value] ?? ""}`}>
        {[1, 2, 3, 4].map((i) => (
          <span key={i} className={`h-2 w-5 rounded-full ${i <= value ? "bg-brand-600" : "bg-paper-sunk ring-1 ring-inset ring-line"}`} />
        ))}
      </span>
    </span>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="py-2.5 first:pt-0 last:pb-0">
      <dt className="text-xs font-medium uppercase tracking-wide text-ink-faint">{label}</dt>
      <dd className="mt-0.5 text-sm text-ink">{children}</dd>
    </div>
  );
}

export function PublicProfilePage() {
  const { userId } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const { data, error, loading, reload } = useAsync(() => api.get<PublicProfile>(`/profiles/${userId}`), [userId]);
  const [msgError, setMsgError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const message = async () => {
    setBusy(true);
    try {
      const c = await api.post<Conversation>("/conversations", { user_id: userId });
      navigate(`/messages/${c.id}`);
    } catch (e) {
      setMsgError(errorMessage(e));
      setBusy(false);
    }
  };

  if (!data) return <LoadState loading={loading} error={error} onRetry={reload} />;

  const p = data;
  const skills = [...p.skills].sort((a, b) => b.proficiency - a.proficiency || a.label.localeCompare(b.label));
  const subtitle = [p.handle ? `@${p.handle}` : null, p.year ? `Year ${p.year}` : null, p.branch].filter(Boolean).join(" · ");
  const canMessage = user?.id !== p.user_id && !p.study_participant;

  return (
    <div className="space-y-6">
      {/* --- header --------------------------------------------------------- */}
      <Card className="overflow-hidden">
        <div className="h-16 bg-gradient-to-r from-brand-100 via-brand-50 to-paper-sunk" aria-hidden />
        <div className="flex flex-wrap items-end justify-between gap-4 px-5 pb-5">
          <div className="flex min-w-0 items-end gap-4">
            <div
              className="-mt-8 flex h-20 w-20 shrink-0 items-center justify-center rounded-full bg-brand-600 text-2xl font-semibold text-white ring-4 ring-paper-raised"
              aria-hidden
            >
              {initials(p.display_name)}
            </div>
            <div className="min-w-0 pb-0.5">
              <h1 className="truncate text-2xl font-semibold">{p.display_name}</h1>
              {subtitle && <p className="text-sm text-ink-soft">{subtitle}</p>}
            </div>
          </div>
          {canMessage && (
            <Button onClick={message} busy={busy}>
              Message
            </Button>
          )}
        </div>
        {(p.primary_roles.length > 0 || p.secondary_roles.length > 0) && (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-5 py-3">
            <span className="mr-1 text-xs font-medium uppercase tracking-wide text-ink-faint">Roles</span>
            {p.primary_roles.map((r) => (
              <span key={r} className="rounded-full bg-brand-50 px-2.5 py-0.5 text-sm font-medium text-brand-800 ring-1 ring-brand-100">
                {r}
              </span>
            ))}
            {p.secondary_roles.length > 0 && <span className="ml-2 mr-1 text-xs text-ink-faint">also</span>}
            {p.secondary_roles.map((r) => (
              <span key={r} className="rounded-full px-2.5 py-0.5 text-sm text-ink-soft ring-1 ring-line" title="Secondary role">
                {r}
              </span>
            ))}
          </div>
        )}
      </Card>

      {p.study_participant && <Alert tone="info">A real student from the study form. They have no account yet, so they can't be invited or messaged.</Alert>}
      {msgError && <Alert tone="error">{msgError}</Alert>}

      <div className="grid gap-6 md:grid-cols-[1fr_18rem]">
        {/* --- main column -------------------------------------------------- */}
        <div className="min-w-0 space-y-6">
          <Section title="Skills" aside="Self-reported">
            {skills.length === 0 ? (
              <Empty>No skills stated yet.</Empty>
            ) : (
              <ul className="divide-y divide-line">
                {skills.map((s) => (
                  <li key={s.label} className="flex items-center justify-between gap-4 py-2.5 first:pt-0 last:pb-0">
                    <span className="min-w-0">
                      <span className="block text-sm font-medium">{s.label}</span>
                      <span className="block text-xs text-ink-soft sm:hidden">{PROFICIENCY[s.proficiency]}</span>
                    </span>
                    <Level value={s.proficiency} />
                  </li>
                ))}
              </ul>
            )}
          </Section>

          <Section title="Projects" aside={p.projects.length ? `${p.projects.length}` : undefined}>
            {p.projects.length === 0 ? (
              <Empty>No projects listed yet.</Empty>
            ) : (
              <ul className="space-y-3">
                {p.projects.map((pr, i) => (
                  <li key={i} className="rounded-md border border-line p-4">
                    <p className="font-medium">{pr.title}</p>
                    {pr.summary && <p className="mt-1 text-sm leading-relaxed text-ink-soft">{pr.summary}</p>}
                    {pr.contribution && (
                      <p className="mt-2 text-sm">
                        <span className="font-medium text-ink-soft">Their part: </span>
                        {pr.contribution}
                      </p>
                    )}
                    {pr.link && (
                      <a className="mt-2 inline-block text-sm text-brand-700 hover:underline" href={pr.link} target="_blank" rel="noreferrer noopener">
                        {hostOf(pr.link)} ↗
                      </a>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </div>

        {/* --- sidebar -------------------------------------------------------- */}
        <div className="space-y-6">
          <Section title="Working style">
            <dl className="divide-y divide-line">
              <Fact label="Time per week">{p.weekly_hours ? `${p.weekly_hours} hours` : <span className="text-ink-faint">Not stated</span>}</Fact>
              <Fact label="Works">{p.work_mode ? WORK_MODE[p.work_mode] ?? p.work_mode : <span className="text-ink-faint">Not stated</span>}</Fact>
              <Fact label="Availability">
                {p.availability_stated ? "Shared (exact times stay private)" : <span className="text-ink-faint">Not stated</span>}
              </Fact>
            </dl>
          </Section>

          <Section title="Interests">
            {p.interests.length === 0 ? (
              <Empty>None listed.</Empty>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {p.interests.map((t) => (
                  <span key={t} className="rounded-full bg-paper-sunk px-2.5 py-0.5 text-sm">
                    {t}
                  </span>
                ))}
              </div>
            )}
          </Section>

          {p.links.length > 0 && (
            <Section title="Links">
              <ul className="space-y-1.5">
                {p.links.map((l) => (
                  <li key={l} className="truncate">
                    <a className="text-sm text-brand-700 hover:underline" href={l} target="_blank" rel="noreferrer noopener">
                      {hostOf(l)} ↗
                    </a>
                  </li>
                ))}
              </ul>
            </Section>
          )}
        </div>
      </div>
    </div>
  );
}
