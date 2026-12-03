"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type CalEvent } from "@/lib/api";

const POLL_MS = 4000;

type State = {
  events: CalEvent[];
  loading: boolean;
  error: string | null;
  lastSynced: number | null;
  arrived: Set<string>; // ids that appeared or changed since the previous poll
};

function signature(e: CalEvent) {
  return `${e.title}|${e.start}|${e.end}|${e.description}`;
}

/** Polls GET /events every 4 s (and on focus) so edits from Claude or Google Calendar appear on their own. */
export function useLiveEvents(rangeStart: string, rangeEnd: string, enabled: boolean) {
  const [state, setState] = useState<State>({
    events: [],
    loading: true,
    error: null,
    lastSynced: null,
    arrived: new Set(),
  });
  const known = useRef<Map<string, string> | null>(null);
  const inFlight = useRef<AbortController | null>(null);
  const rangeKey = `${rangeStart}|${rangeEnd}`;
  const lastRange = useRef(rangeKey);

  const refresh = useCallback(async () => {
    if (!enabled) return;
    inFlight.current?.abort();
    const ctrl = new AbortController();
    inFlight.current = ctrl;
    try {
      const data = await api<{ events: CalEvent[] }>("/events", {
        params: { start: rangeStart, end: rangeEnd },
        signal: ctrl.signal,
      });
      const rangeChanged = lastRange.current !== rangeKey;
      lastRange.current = rangeKey;
      const prev = known.current;
      const arrived = new Set<string>();
      if (prev && !rangeChanged) {
        for (const e of data.events) {
          const sig = prev.get(e.id);
          if (sig === undefined || sig !== signature(e)) arrived.add(e.id);
        }
      }
      known.current = new Map(data.events.map((e) => [e.id, signature(e)]));
      setState({ events: data.events, loading: false, error: null, lastSynced: Date.now(), arrived });
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      const msg = e instanceof ApiError ? e.message : "Couldn't load events.";
      setState((s) => ({ ...s, loading: false, error: msg }));
    }
  }, [enabled, rangeStart, rangeEnd, rangeKey]);

  useEffect(() => {
    if (!enabled) return;
    refresh();
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, POLL_MS);
    const onFocus = () => refresh();
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      window.clearInterval(id);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
      inFlight.current?.abort();
    };
  }, [enabled, refresh]);

  /** Optimistically mark an id as freshly changed (after a local save). */
  const markArrived = useCallback((id: string) => {
    setState((s) => ({ ...s, arrived: new Set([...s.arrived, id]) }));
  }, []);

  return { ...state, refresh, markArrived };
}
