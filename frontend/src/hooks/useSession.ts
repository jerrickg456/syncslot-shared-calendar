"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, tokenStore, type Me } from "@/lib/api";

export function useSession() {
  const [me, setMe] = useState<Me | null>(null);
  const [status, setStatus] = useState<"loading" | "signed-in" | "signed-out">("loading");

  const load = useCallback(async () => {
    if (!tokenStore.get()) {
      setStatus("signed-out");
      return;
    }
    try {
      setMe(await api<Me>("/me"));
      setStatus("signed-in");
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setStatus("signed-out");
      else setStatus("signed-out");
    }
  }, []);

  useEffect(() => {
    load();
    const out = () => {
      setMe(null);
      setStatus("signed-out");
    };
    window.addEventListener("syncslot:signed-out", out);
    return () => window.removeEventListener("syncslot:signed-out", out);
  }, [load]);

  const signOut = useCallback(() => {
    tokenStore.clear();
    setMe(null);
    setStatus("signed-out");
  }, []);

  return { me, setMe, status, signOut, reload: load };
}
