import { useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage } from "../../api/client";
import type { RecommendedSet } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Alert } from "../../components/ui/Feedback";
import { Badge, Card, pct } from "../../components/ui/Display";

/** Joint suggestion for several open positions: a complementary set chosen together,
 *  so two people never fill the same gap (greedy, within 63% of the best set). */
export function SetSuggestionPanel({ projectId, openPositions, onInvite }: {
  projectId: string;
  openPositions: number;
  onInvite: (userId: string, name: string) => Promise<void>;
}) {
  const max = Math.max(1, Math.min(openPositions, 5));
  const [k, setK] = useState(Math.min(2, max));
  const [data, setData] = useState<RecommendedSet | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (openPositions < 2) return null;

  const load = async () => {
    setBusy(true);
    setError(null);
    try {
      setData(await api.get<RecommendedSet>(`/projects/${projectId}/recommendations/set`, { k }));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  if (data && !data.available && data.arm === "ranked_only") return null;

  return (
    <Card className="p-4">
      <h2 className="font-semibold">Fill several places at once</h2>
      <p className="mt-1 text-xs text-ink-soft">
        Picks a set of people together so they don't cover the same gap twice. Chosen greedily, which is provably within 63% of the best possible set
        (in practice it is usually the best set).
      </p>
      <div className="mt-3 flex items-center gap-2">
        <label htmlFor="set-k" className="text-sm">Places to fill</label>
        <select id="set-k" className="input w-20 py-1.5" value={k} onChange={(e) => setK(Number(e.target.value))}>
          {Array.from({ length: max }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
        <Button size="sm" onClick={load} busy={busy}>Suggest a set</Button>
      </div>
      {error && <div className="mt-3"><Alert tone="error">{error}</Alert></div>}
      {data?.available && data.members && (
        <div className="mt-4 space-y-3 text-sm">
          <p className="num">
            Team coverage {pct(data.coverage_before ?? 0)} → <strong>{pct(data.coverage_after ?? 0)}</strong>
            {data.independent_top_k && (
              <span className="text-ink-soft">
                {" "}· the top {data.k} of the list would reach {pct(data.independent_top_k.coverage_after)}
                {data.independent_top_k.redundant.length > 0 && `, with ${data.independent_top_k.redundant.length} overlapping`}
              </span>
            )}
          </p>
          <ol className="space-y-2">
            {data.members.map((m) => (
              <li key={m.profile.user_id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-line p-2">
                <div>
                  <Link to={`/students/${m.profile.user_id}`} className="font-medium hover:underline">{m.profile.display_name}</Link>
                  <span className="num ml-2 text-xs text-ink-soft">+{pct(m.added_coverage, 1)} coverage</span>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {m.covers.length ? m.covers.map((s) => <Badge key={s} tone="brand">{s}</Badge>) : <span className="text-xs text-ink-faint">no listed requirement</span>}
                  </div>
                </div>
                <Button size="sm" variant="secondary" onClick={() => onInvite(m.profile.user_id, m.profile.display_name)}>Invite</Button>
              </li>
            ))}
          </ol>
          {data.still_open && data.still_open.length > 0 && (
            <p className="text-xs text-ink-soft">Still below the desired level: {data.still_open.join(", ")}</p>
          )}
        </div>
      )}
      {data && data.available === false && data.status && <p className="mt-3 text-sm text-ink-soft">No set available ({data.status.replace(/_/g, " ")}).</p>}
    </Card>
  );
}
