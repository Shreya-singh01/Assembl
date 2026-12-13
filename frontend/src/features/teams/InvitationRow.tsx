import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorMessage } from "../../api/client";
import type { BriefUser, Conversation, Invitation } from "../../api/types";
import { useAuth } from "../../app/AuthContext";
import { useUnread } from "../../app/UnreadContext";
import { Button, ButtonLink } from "../../components/ui/Button";
import { Badge, timeAgo } from "../../components/ui/Display";

const STATUS_TONE: Record<string, "brand" | "neutral" | "muted" | "warn"> = {
  pending: "neutral",
  accepted: "brand",
  joined: "brand",
  not_selected: "muted",
  declined: "muted",
  cancelled: "muted",
  expired: "warn",
};

export const STATUS_LABEL: Record<string, string> = {
  accepted: "connected",
  joined: "on the team",
  not_selected: "not selected",
};

const REASONS: Record<string, string> = {
  team_full_or_closed: "the team filled up or closed first",
  team_full: "the team filled up",
  project_closed: "the project was closed",
  already_on_event_team: "already on another team for this event",
};

type Action = "accept" | "decline" | "cancel" | "add-to-team" | "not-selected";

/** A name that links to the person's profile when they still have an account. */
function Person({ u }: { u: BriefUser }) {
  return u.id ? <Link className="font-medium hover:underline" to={`/students/${u.id}`}>{u.display_name}</Link> : <>{u.display_name}</>;
}

export function InvitationRow({ inv, box, onChange }: { inv: Invitation; box: "received" | "sent"; onChange: () => void }) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const { refreshInvitations } = useUnread();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // The person on the other side: the student, or (for the student) the team's creator.
  const meIsStudent = user?.id === inv.candidate.id;
  const other = meIsStudent ? (inv.kind === "invite" ? inv.from_user : inv.owner) : inv.candidate;
  const meIsCreator = !!user && user.id === inv.owner?.id;

  const act = async (action: Action) => {
    setBusy(action);
    setError(null);
    try {
      await api.post(`/invitations/${inv.id}/${action}`);
      onChange();
    } catch (e) {
      setError(errorMessage(e));
      onChange();
    } finally {
      setBusy(null);
      refreshInvitations(); // keep the nav badge in step even without live updates
    }
  };

  const message = async () => {
    if (!other.id) return;
    setBusy("message");
    setError(null);
    try {
      const c = await api.post<Conversation>("/conversations", { user_id: other.id });
      navigate(`/messages/${c.id}`);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(null);
    }
  };

  const project = <Link className="font-medium hover:underline" to={`/projects/${inv.project_id}`}>{inv.project_title}</Link>;
  const headline =
    inv.kind === "invite"
      ? box === "received"
        ? <><Person u={inv.from_user} /> invited you to join {project}</>
        : <>You invited <Person u={inv.candidate} /> to {project}</>
      : box === "received"
        ? <><Person u={inv.from_user} /> asked to join {project}</>
        : <>You asked to join {project}</>;

  const hint =
    inv.status === "accepted"
      ? meIsCreator
        ? "You're connected. Chat with them, then decide whether to add them to the team."
        : "You're connected. The team's creator will decide whether to add you to the team."
      : null;

  return (
    <li className="py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 text-sm">
          <p>{headline}</p>
          <p className="text-xs text-ink-soft">
            {inv.role ? `Role: ${inv.role} · ` : ""}
            {timeAgo(inv.created_at)}
            {inv.reason ? ` · ${REASONS[inv.reason] ?? inv.reason}` : ""}
          </p>
          {inv.message && <p className="mt-1 rounded bg-paper-sunk px-2 py-1 text-sm">“{inv.message}”</p>}
          {hint && <p className="mt-1 text-xs text-ink-soft">{hint}</p>}
          {error && <p className="mt-1 text-xs text-red-700" role="alert">{error}</p>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={STATUS_TONE[inv.status] ?? "neutral"}>{STATUS_LABEL[inv.status] ?? inv.status}</Badge>
          {other.id && (
            <ButtonLink size="sm" variant="ghost" to={`/students/${other.id}`}>
              View profile
            </ButtonLink>
          )}
          {other.id && (inv.status === "accepted" || inv.status === "joined") && (
            <Button size="sm" variant="secondary" onClick={message} busy={busy === "message"} disabled={!!busy}>
              Message
            </Button>
          )}
          {inv.status === "pending" && box === "received" && (
            <>
              <Button size="sm" onClick={() => act("accept")} busy={busy === "accept"} disabled={!!busy}>
                Accept
              </Button>
              <Button size="sm" variant="secondary" onClick={() => act("decline")} busy={busy === "decline"} disabled={!!busy}>
                Decline
              </Button>
            </>
          )}
          {inv.status === "accepted" && meIsCreator && (
            <>
              <Button size="sm" onClick={() => act("add-to-team")} busy={busy === "add-to-team"} disabled={!!busy}>
                Add to team
              </Button>
              <Button size="sm" variant="ghost" onClick={() => act("not-selected")} busy={busy === "not-selected"} disabled={!!busy}>
                Not this time
              </Button>
            </>
          )}
          {inv.status === "pending" && box === "sent" && (
            <Button size="sm" variant="ghost" onClick={() => act("cancel")} busy={busy === "cancel"}>
              Withdraw
            </Button>
          )}
        </div>
      </div>
    </li>
  );
}
