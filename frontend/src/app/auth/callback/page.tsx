"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { tokenStore } from "@/lib/api";
import { Logo } from "@/components/Logo";

export default function AuthCallback() {
  const router = useRouter();
  const [message, setMessage] = useState("Finishing sign-in…");

  useEffect(() => {
    // The backend returns the session token in the URL fragment, which never reaches any server.
    const hash = new URLSearchParams(window.location.hash.slice(1));
    window.history.replaceState(null, "", window.location.pathname);
    const token = hash.get("token");
    const error = hash.get("error");
    if (token) {
      tokenStore.set(token);
      const next = hash.get("next");
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/calendar");
    } else {
      setMessage("Sign-in didn't finish. Taking you back…");
      router.replace(`/?error=${encodeURIComponent(error || "missing_token")}`);
    }
  }, [router]);

  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-6 bg-white">
      <Logo />
      <p className="text-muted">{message}</p>
    </main>
  );
}
