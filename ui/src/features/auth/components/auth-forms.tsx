"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { Alert, Button, Field } from "@/shared/components/ui";
import { setLocaleCookie } from "@/shared/components/interactive";
import { useLocale, useT } from "@/shared/i18n/client";
import { api } from "@/shared/lib/api";
import { errorMessage } from "@/shared/lib/errors";
import type { User } from "@/shared/lib/types";

const linkClass = "font-medium text-primary hover:underline";

function useSubmit() {
  const t = useT();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setError(null);
    setBusy(true);
    try {
      await action();
    } catch (caught) {
      setError(errorMessage(caught, t));
    } finally {
      setBusy(false);
    }
  }
  return { error, busy, run };
}

export function LoginForm({ next }: { next: string }) {
  const t = useT();
  const router = useRouter();
  const { error, busy, run } = useSubmit();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      const user = await api<User>("/auth/login", { method: "POST", body: { email, password } });
      setLocaleCookie(user.ui_language);
      router.replace(user.onboarding_completed ? next : "/onboarding");
      router.refresh();
    });
  }

  return (
    <form onSubmit={submit} className="space-y-5" noValidate>
      {error ? <Alert>{error}</Alert> : null}
      <Field label={t("auth.email")} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      <Field label={t("auth.password")} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
      <div className="text-right text-sm">
        <Link href="/forgot-password" className={linkClass}>
          {t("auth.forgotLink")}
        </Link>
      </div>
      <Button type="submit" loading={busy} className="w-full">
        {t("auth.loginSubmit")}
      </Button>
      <p className="text-center text-sm text-muted">
        {t("auth.noAccount")}{" "}
        <Link href="/signup" className={linkClass}>
          {t("auth.createAccountLink")}
        </Link>
      </p>
    </form>
  );
}

/** A four-step strength hint under the password. It only guides the student; the rules that
 *  matter (the minimum length) are enforced on submit and by the server. */
function PasswordMeter({ password }: { password: string }) {
  const t = useT();
  if (!password) return null;
  const score =
    (password.length >= 10 ? 1 : 0) +
    (/\d/.test(password) ? 1 : 0) +
    (/[a-z]/.test(password) && /[A-Z]/.test(password) ? 1 : 0) +
    (/[^A-Za-z0-9]/.test(password) || password.length >= 16 ? 1 : 0);
  const level = password.length < 10 ? 0 : Math.max(score, 1);
  const labels = [t("auth.strengthShort"), t("auth.strengthWeak"), t("auth.strengthFair"), t("auth.strengthGood"), t("auth.strengthStrong")];
  const colours = ["bg-danger", "bg-danger", "bg-warning", "bg-info", "bg-success"];
  return (
    <div className="-mt-2" aria-live="polite">
      <div className="flex gap-1.5" aria-hidden>
        {[1, 2, 3, 4].map((step) => (
          <span key={step} className={`h-1.5 flex-1 rounded-full transition-colors ${level >= step ? colours[level] : "bg-surface-3"}`} />
        ))}
      </div>
      <p className="mt-1.5 text-xs text-muted">
        {t("auth.strengthLabel")}: <span className="font-medium text-ink">{labels[level]}</span>
      </p>
    </div>
  );
}

export function SignupForm() {
  const t = useT();
  const locale = useLocale();
  const router = useRouter();
  const { error, busy, run } = useSubmit();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);

  function submit(event: FormEvent) {
    event.preventDefault();
    setLocalError(null);
    if (password.length < 10) {
      setLocalError(t("auth.passwordHint"));
      return;
    }
    void run(async () => {
      await api<User>("/auth/signup", {
        method: "POST",
        body: { email, password, display_name: name, ui_language: locale },
      });
      router.replace("/onboarding");
      router.refresh();
    });
  }

  return (
    <form onSubmit={submit} className="space-y-5" noValidate>
      {error ? <Alert>{error}</Alert> : null}
      <Field label={t("auth.name")} autoComplete="name" required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
      <Field label={t("auth.email")} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      <Field
        label={t("auth.password")}
        type="password"
        autoComplete="new-password"
        required
        hint={t("auth.passwordHint")}
        error={localError}
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      <PasswordMeter password={password} />
      <Button type="submit" loading={busy} className="w-full">
        {t("auth.signupSubmit")}
      </Button>
      <p className="text-center text-sm text-muted">
        {t("auth.haveAccount")}{" "}
        <Link href="/login" className={linkClass}>
          {t("auth.signInLink")}
        </Link>
      </p>
    </form>
  );
}

export function ForgotPasswordForm() {
  const t = useT();
  const { error, busy, run } = useSubmit();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);

  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await api("/auth/forgot-password", { method: "POST", body: { email } });
      setSent(true);
    });
  }

  if (sent) {
    return (
      <div className="space-y-5">
        <Alert tone="success">{t("auth.forgotSent")}</Alert>
        <Link href="/login" className={linkClass}>
          {t("auth.backToSignIn")}
        </Link>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="space-y-5" noValidate>
      {error ? <Alert>{error}</Alert> : null}
      <Field label={t("auth.email")} type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
      <Button type="submit" loading={busy} className="w-full">
        {t("auth.forgotSubmit")}
      </Button>
      <p className="text-center text-sm">
        <Link href="/login" className={linkClass}>
          {t("auth.backToSignIn")}
        </Link>
      </p>
    </form>
  );
}

export function ResetPasswordForm({ token }: { token: string | null }) {
  const t = useT();
  const { error, busy, run } = useSubmit();
  const [password, setPassword] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  if (!token) {
    return (
      <div className="space-y-5">
        <Alert>{t("auth.resetMissingToken")}</Alert>
        <Link href="/forgot-password" className={linkClass}>
          {t("auth.forgotLink")}
        </Link>
      </div>
    );
  }

  if (done) {
    return (
      <div className="space-y-5">
        <Alert tone="success">{t("auth.resetDone")}</Alert>
        <Link href="/login" className={linkClass}>
          {t("auth.loginSubmit")}
        </Link>
      </div>
    );
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    setLocalError(null);
    if (password.length < 10) {
      setLocalError(t("auth.passwordHint"));
      return;
    }
    void run(async () => {
      await api("/auth/reset-password", { method: "POST", body: { token, new_password: password } });
      setDone(true);
    });
  }

  return (
    <form onSubmit={submit} className="space-y-5" noValidate>
      {error ? <Alert>{error}</Alert> : null}
      <Field
        label={t("auth.newPassword")}
        type="password"
        autoComplete="new-password"
        required
        hint={t("auth.passwordHint")}
        error={localError}
        value={password}
        onChange={(e) => setPassword(e.target.value)}
      />
      <Button type="submit" loading={busy} className="w-full">
        {t("auth.resetSubmit")}
      </Button>
    </form>
  );
}

export function VerifyEmail({ token }: { token: string | null }) {
  const t = useT();
  const [state, setState] = useState<"working" | "done" | "failed">(token ? "working" : "failed");
  const started = useRef(false);

  useEffect(() => {
    // The token works once, so guard against React Strict Mode running this effect twice.
    if (!token || started.current) return;
    started.current = true;
    api("/auth/verify-email", { method: "POST", body: { token } })
      .then(() => setState("done"))
      .catch(() => setState("failed"));
  }, [token]);

  if (state === "working") return <Alert tone="info">{t("auth.verifyWorking")}</Alert>;
  if (state === "done") {
    return (
      <div className="space-y-5">
        <Alert tone="success">{t("auth.verifyDone")}</Alert>
        <Link href="/dashboard" className={linkClass}>
          {t("auth.verifyContinue")}
        </Link>
      </div>
    );
  }
  return (
    <div className="space-y-5">
      <Alert>{token ? t("auth.verifyFailed") : t("auth.verifyMissingToken")}</Alert>
      <Link href="/dashboard" className={linkClass}>
        {t("auth.verifyContinue")}
      </Link>
    </div>
  );
}

// ---- google-button.tsx ----

/** The multi-colour Google "G". Inline so it needs no image request and follows no theme. */
function GoogleG() {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" aria-hidden>
      <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.5h6.5a5.6 5.6 0 0 1-2.4 3.7v3h3.9c2.3-2.1 3.5-5.2 3.5-8.9z" />
      <path fill="#34A853" d="M12 24c3.2 0 6-1.1 7.9-2.9l-3.9-3c-1.1.7-2.5 1.2-4 1.2-3.1 0-5.7-2.1-6.6-4.9H1.4v3.1A12 12 0 0 0 12 24z" />
      <path fill="#FBBC05" d="M5.4 14.3a7.2 7.2 0 0 1 0-4.6V6.6H1.4a12 12 0 0 0 0 10.8l4-3.1z" />
      <path fill="#EA4335" d="M12 4.8c1.8 0 3.3.6 4.6 1.8l3.4-3.4A12 12 0 0 0 1.4 6.6l4 3.1C6.3 6.9 8.9 4.8 12 4.8z" />
    </svg>
  );
}

/** "Continue with Google". A plain link, because the browser must leave the app and come back. */
export function GoogleSignIn({ next = "/dashboard" }: { next?: string }) {
  const t = useT();
  const locale = useLocale();
  const href = `/api/v1/auth/google/start?lang=${locale}&next=${encodeURIComponent(next)}`;
  return (
    <div className="mb-6">
      <a
        href={href}
        className="flex h-11 w-full items-center justify-center gap-3 rounded-control border border-border-strong bg-surface-2/60 text-sm font-medium text-ink shadow-card transition-colors hover:border-faint hover:bg-surface-3/80"
      >
        <GoogleG />
        {t("auth.google.button")}
      </a>
      <div className="mt-5 flex items-center gap-3 text-xs uppercase tracking-wide text-faint" aria-hidden>
        <span className="h-px flex-1 bg-border" />
        {t("auth.or")}
        <span className="h-px flex-1 bg-border" />
      </div>
    </div>
  );
}

// ---- verify-banner.tsx ----

export function VerifyBanner({ email }: { email: string }) {
  const t = useT();
  const [state, setState] = useState<"idle" | "sending" | "sent">("idle");
  const [error, setError] = useState<string | null>(null);

  async function resend() {
    setState("sending");
    setError(null);
    try {
      await api("/auth/resend-verification", { method: "POST" });
      setState("sent");
    } catch (caught) {
      setError(errorMessage(caught, t));
      setState("idle");
    }
  }

  return (
    <div role="status" className="border-b border-warning/30 bg-warning/10 px-4 py-2.5 text-sm sm:px-8">
      <span>{t("auth.bannerText", { email })}</span>{" "}
      {state === "sent" ? (
        <span className="font-medium">{t("auth.bannerSent")}</span>
      ) : (
        <button
          type="button"
          onClick={() => void resend()}
          disabled={state === "sending"}
          className="font-medium text-primary underline disabled:opacity-60"
        >
          {t("auth.bannerResend")}
        </button>
      )}
      {error ? <span className="ml-2 text-danger">{error}</span> : null}
    </div>
  );
}
