// Pages reached from e-mailed links (verify e-mail, reset password, claim a
// study profile) and the "forgot password" / "claim" request forms.
//
// Links carry the token in the URL fragment (#token=...), which browsers never
// send to a server, so it stays out of logs and Referer headers.

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, errorMessage } from "../../api/client";
import { useAuth, type SessionResponse } from "../../app/AuthContext";
import { Button, buttonClass } from "../../components/ui/Button";
import { Alert, Spinner } from "../../components/ui/Feedback";
import { Field } from "../../components/ui/Form";
import { AuthShell } from "./AuthPages";

function tokenFromHash(hash: string = window.location.hash): string {
  return new URLSearchParams(hash.replace(/^#/, "")).get("token") ?? "";
}

/** Read the token once and remove it from the address bar. */
function useLinkToken(): string {
  const [token] = useState(() => tokenFromHash());
  useEffect(() => {
    if (window.location.hash) window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }, []);
  return token;
}

const BAD_LINK = "This link is invalid or has expired.";

export function VerifyEmailPage() {
  const token = useLinkToken();
  const { user, refresh } = useAuth();
  const [state, setState] = useState<"working" | "done" | "error">(token ? "working" : "error");
  const [error, setError] = useState(token ? "" : BAD_LINK);
  const started = useRef(false);

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true; // React strict mode runs effects twice; the token is single-use
    api
      .post("/auth/verify-email", { token })
      .then(async () => {
        setState("done");
        await refresh().catch(() => undefined);
      })
      .catch((e) => {
        setState("error");
        setError(errorMessage(e));
      });
  }, [token, refresh]);

  return (
    <AuthShell title="Confirm your e-mail" footer={<Link className="text-brand-700 underline" to={user ? "/dashboard" : "/login"}>{user ? "Go to your dashboard" : "Sign in"}</Link>}>
      {state === "working" && <Spinner label="Confirming" />}
      {state === "done" && <Alert tone="success">Thanks, your e-mail address is confirmed.</Alert>}
      {state === "error" && (
        <Alert tone="error">
          {error} {user ? "Use “Resend” in the banner at the top of the app to get a new link." : "Sign in to request a new link."}
        </Alert>
      )}
    </AuthShell>
  );
}

function RequestLinkForm({ endpoint, button, sent }: { endpoint: string; button: string; sent: string }) {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.post(endpoint, { email });
      setDone(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (done) return <Alert tone="success">{sent}</Alert>;
  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      {error && <Alert tone="error">{error}</Alert>}
      <Field label="E-mail">{(id) => <input id={id} className="input" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />}</Field>
      <Button type="submit" className="w-full" busy={busy} disabled={!email.includes("@")}>
        {button}
      </Button>
    </form>
  );
}

export function ForgotPasswordPage() {
  return (
    <AuthShell title="Reset your password" footer={<Link className="text-brand-700 underline" to="/login">Back to sign in</Link>}>
      <p className="mb-4 text-sm text-ink-soft">Enter the e-mail you signed up with and we'll send you a link to choose a new password.</p>
      <RequestLinkForm
        endpoint="/auth/password/forgot"
        button="Send reset link"
        sent="If that address has an account, a reset link is on its way. It works for one hour. Check your spam folder if it doesn't arrive."
      />
    </AuthShell>
  );
}

function NewPasswordFields({ value, onChange }: { value: { password: string; again: string }; onChange: (v: { password: string; again: string }) => void }) {
  return (
    <>
      <Field label="New password" hint="At least 10 characters.">
        {(id) => <input id={id} className="input" type="password" autoComplete="new-password" value={value.password} onChange={(e) => onChange({ ...value, password: e.target.value })} />}
      </Field>
      <Field label="Repeat password">
        {(id) => <input id={id} className="input" type="password" autoComplete="new-password" value={value.again} onChange={(e) => onChange({ ...value, again: e.target.value })} />}
      </Field>
    </>
  );
}

function passwordProblem(p: { password: string; again: string }): string | null {
  if (p.password.length < 10) return "Use a password of at least 10 characters.";
  if (p.password !== p.again) return "The passwords don't match.";
  return null;
}

export function ResetPasswordPage() {
  const token = useLinkToken();
  const [pw, setPw] = useState({ password: "", again: "" });
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(token ? null : BAD_LINK);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const problem = passwordProblem(pw);
    if (problem) return setError(problem);
    setBusy(true);
    setError(null);
    try {
      await api.post("/auth/password/reset", { token, new_password: pw.password });
      setDone(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell title="Choose a new password" footer={<Link className="text-brand-700 underline" to="/forgot-password">Request a new link</Link>}>
      {done ? (
        <div className="space-y-4">
          <Alert tone="success">Your password has been changed and you've been signed out everywhere.</Alert>
          <Link className={buttonClass("primary", "md", "w-full")} to="/login">
            Sign in
          </Link>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4" noValidate>
          {error && <Alert tone="error">{error}</Alert>}
          <NewPasswordFields value={pw} onChange={setPw} />
          <Button type="submit" className="w-full" busy={busy} disabled={!token}>
            Set new password
          </Button>
        </form>
      )}
    </AuthShell>
  );
}

interface ClaimInfo {
  display_name: string;
  handle: string;
  email_hint: string;
}

/** /claim without a token asks for the e-mail; with a token (from the e-mail) it finishes the claim. */
export function ClaimPage() {
  const token = useLinkToken();
  return token ? <ClaimComplete token={token} /> : <ClaimStart />;
}

function ClaimStart() {
  return (
    <AuthShell title="Claim your study profile" footer={<Link className="text-brand-700 underline" to="/login">Back to sign in</Link>}>
      <p className="mb-4 text-sm text-ink-soft">
        If you filled in the Assembl student form, your profile may already be on Assembl. Enter the e-mail you used in the form and we'll send you a link to
        set a password and take it over.
      </p>
      <RequestLinkForm
        endpoint="/auth/claim/start"
        button="Send claim link"
        sent="If that address filled in the study form, a link is on its way. It works for 24 hours. Check your spam folder if it doesn't arrive."
      />
    </AuthShell>
  );
}

function ClaimComplete({ token }: { token: string }) {
  const { acceptSession } = useAuth();
  const navigate = useNavigate();
  const [info, setInfo] = useState<ClaimInfo | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [pw, setPw] = useState({ password: "", again: "" });
  const [handle, setHandle] = useState("");
  const [terms, setTerms] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .post<ClaimInfo>("/auth/claim/info", { token })
      .then((i) => {
        setInfo(i);
        setHandle(i.handle.startsWith("study-") ? "" : i.handle);
      })
      .catch((e) => setLoadError(errorMessage(e)));
  }, [token]);

  const handleOk = !handle || /^[a-zA-Z0-9_]{3,24}$/.test(handle);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const problem = passwordProblem(pw);
    if (problem) return setError(problem);
    if (!handleOk) return setError("Handles use 3–24 letters, digits or underscores.");
    if (!terms) return setError("Please accept the data-use terms to continue.");
    setBusy(true);
    setError(null);
    try {
      acceptSession(
        await api.post<SessionResponse>("/auth/claim/complete", { token, password: pw.password, handle: handle || null, accept_terms: true }),
      );
      navigate("/profile", { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell title="Claim your study profile" footer={<Link className="text-brand-700 underline" to="/claim">Request a new link</Link>}>
      {loadError ? (
        <Alert tone="error">{loadError}</Alert>
      ) : !info ? (
        <Spinner />
      ) : (
        <form onSubmit={submit} className="space-y-4" noValidate>
          <p className="text-sm text-ink-soft">
            Welcome, <strong>{info.display_name}</strong>. This sets up sign-in for <strong>{info.email_hint}</strong>. Your profile from the form stays as it is;
            you can edit it afterwards.
          </p>
          {error && <Alert tone="error">{error}</Alert>}
          <Field label="Handle" hint="How teammates find and invite you, e.g. asha_k. Leave empty to keep the generated one." error={handleOk ? undefined : "3–24 letters, digits or underscores"}>
            {(id) => <input id={id} className="input" autoComplete="username" placeholder={info.handle} maxLength={24} value={handle} onChange={(e) => setHandle(e.target.value)} />}
          </Field>
          <NewPasswordFields value={pw} onChange={setPw} />
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1" checked={terms} onChange={(e) => setTerms(e.target.checked)} />
            <span>
              I agree that Assembl stores my account and profile as described in the{" "}
              <Link to="/privacy" className="text-brand-700 underline">
                privacy notice
              </Link>
              .
            </span>
          </label>
          <Button type="submit" className="w-full" busy={busy}>
            Claim profile and sign in
          </Button>
        </form>
      )}
    </AuthShell>
  );
}

/** Shown inside the app until the account's e-mail is confirmed. */
export function VerifyEmailBanner() {
  const { user } = useAuth();
  const [state, setState] = useState<"idle" | "busy" | "sent" | "error">("idle");
  const [error, setError] = useState("");
  if (!user || user.email_verified) return null;

  const resend = async () => {
    setState("busy");
    try {
      await api.post("/auth/resend-verification");
      setState("sent");
    } catch (e) {
      setError(errorMessage(e));
      setState("error");
    }
  };

  return (
    <div className="mb-6" role="status">
      <Alert tone="warning">
        Please confirm your e-mail address: we sent a link to <strong>{user.email}</strong>.{" "}
        {state === "sent" ? (
          "A new link is on its way."
        ) : state === "error" ? (
          error
        ) : (
          <button type="button" className="font-medium underline" disabled={state === "busy"} onClick={resend}>
            Resend the link
          </button>
        )}
      </Alert>
    </div>
  );
}
