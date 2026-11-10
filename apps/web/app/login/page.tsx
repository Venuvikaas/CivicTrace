"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { browserCsrf } from "../../lib/browser-csrf";

interface Account { user: { displayName: string }; expiresAt: number }

export default function LoginPage(): React.JSX.Element {
  const [status, setStatus] = useState<"loading" | "anonymous" | "authenticated" | "unavailable">("loading");
  const [account, setAccount] = useState<Account | null>(null);
  const [csrf, setCsrf] = useState("");
  const [failed, setFailed] = useState(false);
  const [signedOut, setSignedOut] = useState(false);
  const [returnTo, setReturnTo] = useState("/cases");
  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams(window.location.search);
    fetch("/auth/session", { cache: "no-store", credentials: "same-origin", signal: controller.signal })
      .then(async response => {
        if (controller.signal.aborted) return;
        setFailed(query.has("error"));
        setSignedOut(query.get("signedOut") === "1");
        setReturnTo(query.get("returnTo") || "/cases");
        if (response.status === 401) { setStatus("anonymous"); return; }
        if (!response.ok) throw new Error("Sign-in unavailable");
        const value = await response.json() as Account;
        setAccount(value); setCsrf(browserCsrf() || ""); setStatus("authenticated");
      }).catch(() => { if (!controller.signal.aborted) setStatus("unavailable"); });
    return () => controller.abort();
  }, []);
  return <section className="mx-auto max-w-xl rounded-sm border border-rule bg-paper p-8 shadow-ledger" aria-label="CivicTrace account">
    <p className="ledger-kicker">CivicTrace / Account</p>
    <h1 className="mt-3 font-display text-4xl text-ink">{status === "authenticated" ? "Your account" : "Sign in to your casework"}</h1>
    {status === "loading" ? <p className="mt-4 text-sm text-ink-soft" role="status">Checking your session…</p> : null}
    {failed ? <p className="mt-4 text-sm text-danger" role="alert">Sign-in could not be completed. Please try again.</p> : null}
    {signedOut && status !== "authenticated" ? <p className="mt-4 text-sm text-ink-soft" role="status">You’re signed out of CivicTrace.</p> : null}
    {status === "unavailable" ? <p className="mt-4 text-sm text-ink-soft" role="alert">Sign-in is currently unavailable. Please try again later.</p> : null}
    {status === "anonymous" ? <>
      <p className="mt-4 text-sm leading-6 text-ink-soft">Continue with your organization’s identity provider. Workspace and case access follow your existing permissions.</p>
      <form action="/auth/login" method="post" className="mt-6">
        <input type="hidden" name="returnTo" value={returnTo} />
        <button className="rounded-sm bg-accent px-5 py-3 text-sm font-semibold text-white" type="submit">Continue to sign in</button>
      </form>
    </> : null}
    {status === "authenticated" && account ? <>
      <p className="mt-4 text-sm text-ink-soft">Signed in as <strong className="text-ink">{account.user.displayName}</strong>.</p>
      <p className="mt-2 text-sm text-ink-soft">Session ends at {new Date(account.expiresAt * 1000).toLocaleTimeString()}.</p>
      <div className="mt-6 flex items-center gap-5">
        <Link href="/cases" className="text-sm font-semibold text-accent underline underline-offset-4">Open cases</Link>
        <form action="/auth/logout" method="post">
          <input type="hidden" name="csrf" value={csrf} />
          <button type="submit" disabled={!csrf} className="rounded-sm border border-rule px-4 py-2 text-sm font-semibold text-ink disabled:opacity-50">Sign out</button>
        </form>
      </div>
    </> : null}
  </section>;
}
