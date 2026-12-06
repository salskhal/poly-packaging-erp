"use client";

import { useEffect, useState, type FormEvent } from "react";
import { apiPost, errorMessage } from "@/lib/client-api";

export function LoginForm() {
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  // Until React has attached onSubmit, a click would fall back to a native form
  // submission. Keep the button disabled until then (and use POST regardless) so
  // credentials can never end up in a URL, browser history or server logs.
  const [hydrated, setHydrated] = useState(false);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setHydrated(true);
  }, []);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setPending(true);
    const form = new FormData(event.currentTarget);
    try {
      const res = await apiPost("/api/auth/login", {
        username: String(form.get("username") ?? ""),
        password: String(form.get("password") ?? ""),
      });
      if (!res.ok) {
        setError(
          res.status === 401
            ? "Invalid email or password."
            : await errorMessage(res, "Sign-in failed. Please try again."),
        );
        return;
      }
      // Full document navigation: nothing rendered for a previous session (client
      // router cache, React state) can survive into the new user's session.
      window.location.replace("/");
    } catch {
      setError("The server could not be reached. Check that the API is running.");
    } finally {
      setPending(false);
    }
  }

  return (
    <form method="post" onSubmit={onSubmit} className="space-y-4" noValidate>
      <div>
        <label htmlFor="username" className="block text-sm font-medium">
          Work email
        </label>
        <input
          id="username"
          name="username"
          type="email"
          autoComplete="username"
          required
          className="mt-1 w-full rounded-md border border-border bg-white px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand/20"
        />
      </div>
      <div>
        <label htmlFor="password" className="block text-sm font-medium">
          Password
        </label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
          className="mt-1 w-full rounded-md border border-border bg-white px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand/20"
        />
      </div>
      {error && (
        <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </p>
      )}
      <button
        type="submit"
        disabled={pending || !hydrated}
        data-ready={hydrated ? "true" : "false"}
        className="w-full rounded-md bg-brand px-3 py-2 text-sm font-semibold text-white hover:bg-brand-strong disabled:opacity-60"
      >
        {pending ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}
