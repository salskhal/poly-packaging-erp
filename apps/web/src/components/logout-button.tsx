"use client";

import { useState } from "react";
import { LogOut } from "lucide-react";
import { apiPost } from "@/lib/client-api";
import { Button } from "./ui/button";

export function LogoutButton() {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onClick() {
    setPending(true);
    setError(null);
    try {
      const res = await apiPost("/api/auth/logout");
      // 204 = revoked; 401 = the session was already invalid. Anything else means
      // the session may still be active, so do not pretend the user is signed out.
      if (res.status === 204 || res.status === 401) {
        // Full document navigation discards every in-memory page of this session.
        window.location.replace("/login");
        return;
      }
      setError("Sign-out failed. Please try again.");
    } catch {
      setError("Sign-out failed: the server could not be reached.");
    } finally {
      setPending(false);
    }
  }

  return (
    <span className="flex items-center gap-2">
      {error && (
        <span role="alert" className="text-xs text-red-700">
          {error}
        </span>
      )}
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={onClick}
        disabled={pending}
      >
        <LogOut className="size-3.5" />
        <span>{pending ? "Signing out…" : "Sign out"}</span>
      </Button>
    </span>
  );
}
