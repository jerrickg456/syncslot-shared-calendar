"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { DateTime } from "luxon";
import { AnimatePresence, motion } from "motion/react";
import { CheckCircle2, ExternalLink, Loader2, Trash2, X } from "lucide-react";
import { api, ApiError, type CalEvent, type ConflictPayload, type Suggestion } from "@/lib/api";
import { allZones, dt, zoneShort } from "@/lib/time";
import { useToast } from "@/components/Toaster";
import { ConflictPanel } from "./ConflictPanel";

export type ModalState =
  | { mode: "create"; start: DateTime; end: DateTime }
  | { mode: "edit"; event: CalEvent }
  | null;

type Props = {
  state: ModalState;
  zone: string;
  onClose: () => void;
  onSaved: (ev: CalEvent, verb: "Booked" | "Saved") => void;
  onDeleted: (ev: CalEvent) => void;
};

const DURATIONS = [30, 45, 60, 90, 120];
const SOURCE_LABEL: Record<string, string> = {
  web: "on this site",
  claude_mcp: "through Claude",
  google_calendar: "in Google Calendar",
};

type Check = { status: "idle" | "checking" | "free" | "invalid" | "conflict" | "error"; payload?: ConflictPayload; message?: string };

export function EventModal({ state, zone, onClose, onSaved, onDeleted }: Props) {
  const toast = useToast();
  const editing = state?.mode === "edit" ? state.event : null;
  const zones = useMemo(() => allZones(), []);

  const [title, setTitle] = useState("");
  const [tz, setTz] = useState(zone);
  const [date, setDate] = useState("");
  const [startT, setStartT] = useState("");
  const [endT, setEndT] = useState("");
  const [description, setDescription] = useState("");
  const [check, setCheck] = useState<Check>({ status: "idle" });
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const titleRef = useRef<HTMLInputElement>(null);

  // Initialise the form whenever the modal opens.
  useEffect(() => {
    if (!state) return;
    let s: DateTime, e: DateTime, z: string;
    if (state.mode === "create") {
      z = zone;
      s = state.start.setZone(z);
      e = state.end.setZone(z);
      setTitle("");
      setDescription("");
    } else {
      z = state.event.timezone || zone;
      s = dt(state.event.start, z);
      e = dt(state.event.end, z);
      setTitle(state.event.title);
      setDescription(state.event.description || "");
    }
    setTz(z);
    setDate(s.toISODate()!);
    setStartT(s.toFormat("HH:mm"));
    setEndT(e.toFormat("HH:mm"));
    setCheck({ status: "idle" });
    setConfirmDelete(false);
    setSaving(false);
    window.setTimeout(() => titleRef.current?.focus(), 60);
  }, [state, zone]);

  const startLocal = date && startT ? `${date}T${startT}` : "";
  // An end time earlier than the start means the event crosses midnight.
  const endLocal = useMemo(() => {
    if (!date || !endT || !startT) return "";
    if (endT > startT) return `${date}T${endT}`;
    const next = DateTime.fromISO(date).plus({ days: 1 }).toISODate();
    return `${next}T${endT}`;
  }, [date, startT, endT]);
  const durationMin = useMemo(() => {
    if (!startLocal || !endLocal) return 0;
    return DateTime.fromISO(endLocal).diff(DateTime.fromISO(startLocal), "minutes").minutes;
  }, [startLocal, endLocal]);

  // Live conflict check while the user edits the time.
  useEffect(() => {
    if (!state || !startLocal || !endLocal) return;
    if (durationMin <= 0 || durationMin > 24 * 60) {
      setCheck({ status: "invalid", message: "End time must be after the start time." });
      return;
    }
    if (editing) {
      const sameTimes =
        dt(editing.start, tz).toFormat("yyyy-MM-dd'T'HH:mm") === startLocal &&
        dt(editing.end, tz).toFormat("yyyy-MM-dd'T'HH:mm") === endLocal;
      if (sameTimes) {
        setCheck({ status: "idle" });
        return;
      }
    }
    const ctrl = new AbortController();
    setCheck((c) => ({ ...c, status: "checking" }));
    const t = window.setTimeout(async () => {
      try {
        const res = await api<ConflictPayload>("/events/check", {
          method: "POST",
          body: { start: startLocal, end: endLocal, timezone: tz, exclude_event_id: editing?.id, title },
          signal: ctrl.signal,
        });
        setCheck(res.conflict ? { status: "conflict", payload: res } : { status: "free" });
      } catch (e) {
        if ((e as Error).name !== "AbortError") setCheck({ status: "error", message: (e as Error).message });
      }
    }, 380);
    return () => {
      ctrl.abort();
      window.clearTimeout(t);
    };
    // title intentionally excluded: renaming doesn't change availability
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, startLocal, endLocal, tz, editing, durationMin]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && state && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [state, onClose]);

  const setDuration = (min: number) => {
    if (!startLocal) return;
    setEndT(DateTime.fromISO(startLocal).plus({ minutes: min }).toFormat("HH:mm"));
  };

  const pickSuggestion = (s: Suggestion) => {
    const sd = dt(s.start, tz);
    const ed = dt(s.end, tz);
    setDate(sd.toISODate()!);
    setStartT(sd.toFormat("HH:mm"));
    setEndT(ed.toFormat("HH:mm"));
  };

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || check.status === "invalid") return;
    setSaving(true);
    const body = { title: title.trim(), start: startLocal, end: endLocal, timezone: tz, description };
    try {
      const ev = editing
        ? await api<CalEvent>(`/events/${editing.id}`, { method: "PATCH", body })
        : await api<CalEvent>("/events", { method: "POST", body });
      onSaved(ev, editing ? "Saved" : "Booked");
    } catch (err) {
      if (err instanceof ApiError && err.conflict) {
        setCheck({ status: "conflict", payload: err.conflict });
        toast("Someone took that slot. Pick one of the open times.", "error");
      } else {
        toast((err as Error).message, "error");
      }
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!editing) return;
    if (!confirmDelete) {
      setConfirmDelete(true);
      return;
    }
    setSaving(true);
    try {
      await api(`/events/${editing.id}`, { method: "DELETE" });
      onDeleted(editing);
    } catch (err) {
      toast((err as Error).message, "error");
      setSaving(false);
    }
  };

  const label = "mb-1.5 block text-xs font-medium text-muted";
  const input =
    "w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-text outline-none transition-[border-color,box-shadow] placeholder:text-faint focus:border-focus focus:ring-4 focus:ring-focus/10";

  return (
    <AnimatePresence>
      {state && (
        <motion.div
          className="fixed inset-0 z-50 flex items-end justify-center bg-[#0f172a]/30 backdrop-blur-[3px] sm:items-center sm:p-6"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={(e) => e.target === e.currentTarget && onClose()}
        >
          <motion.form
            onSubmit={save}
            role="dialog"
            aria-modal="true"
            aria-labelledby="event-modal-title"
            initial={{ y: 24, opacity: 0, scale: 0.98 }}
            animate={{ y: 0, opacity: 1, scale: 1 }}
            exit={{ y: 16, opacity: 0, scale: 0.98 }}
            transition={{ type: "spring", stiffness: 380, damping: 32 }}
            className="scroll-quiet max-h-[94vh] w-full max-w-xl overflow-y-auto rounded-t-2xl border border-line bg-white p-6 elev-3 sm:rounded-2xl"
          >
            <div className="mb-5 flex items-start justify-between gap-4">
              <div>
                <h2 id="event-modal-title" className="font-display text-xl font-semibold">
                  {editing ? "Edit event" : "New event"}
                </h2>
                {editing && (
                  <p className="mt-1 flex items-center gap-1.5 text-sm text-muted">
                    <span className="size-2 rounded-full" style={{ background: editing.owner.color }} />
                    Booked by {editing.is_mine ? "you" : editing.owner.name} {SOURCE_LABEL[editing.source] ?? ""}
                    {editing.updated_by && editing.updated_by.email !== editing.owner.email
                      ? `, last edited by ${editing.updated_by.name}`
                      : ""}
                  </p>
                )}
              </div>
              <button type="button" onClick={onClose} className="rounded-lg p-1.5 text-muted hover:bg-surface-2" aria-label="Close">
                <X className="size-5" />
              </button>
            </div>

            <div className="space-y-4">
              <div>
                <label htmlFor="ev-title" className={label}>
                  Title
                </label>
                <input
                  id="ev-title"
                  ref={titleRef}
                  required
                  maxLength={200}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="Design sync"
                  className={input}
                />
              </div>

              <div className="grid grid-cols-2 gap-3 sm:grid-cols-[1.3fr_1fr_1fr]">
                <div className="col-span-2 sm:col-span-1">
                  <label htmlFor="ev-date" className={label}>
                    Date
                  </label>
                  <input id="ev-date" type="date" required value={date} onChange={(e) => setDate(e.target.value)} className={input} />
                </div>
                <div>
                  <label htmlFor="ev-start" className={label}>
                    Start
                  </label>
                  <input id="ev-start" type="time" required step={300} value={startT} onChange={(e) => setStartT(e.target.value)} className={`${input} tabular`} />
                </div>
                <div>
                  <label htmlFor="ev-end" className={label}>
                    End
                  </label>
                  <input id="ev-end" type="time" required step={300} value={endT} onChange={(e) => setEndT(e.target.value)} className={`${input} tabular`} />
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                {DURATIONS.map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setDuration(m)}
                    className={`tabular rounded-md border px-2.5 py-1 text-xs transition-colors ${
                      durationMin === m ? "border-focus bg-focus-soft text-focus" : "border-line text-muted hover:bg-surface-2 hover:text-text"
                    }`}
                  >
                    {m < 60 ? `${m} min` : `${m / 60} h`}
                  </button>
                ))}
              </div>

              <div>
                <label htmlFor="ev-tz" className={label}>
                  Time zone
                </label>
                <select id="ev-tz" value={tz} onChange={(e) => setTz(e.target.value)} className={input}>
                  {zones.map((z) => (
                    <option key={z} value={z}>
                      {z.replace(/_/g, " ")} ({zoneShort(z)})
                    </option>
                  ))}
                </select>
              </div>

              <div aria-live="polite" className="min-h-6">
                {check.status === "checking" && (
                  <p className="flex items-center gap-2 text-sm text-muted">
                    <Loader2 className="size-4 animate-spin" /> Checking everyone&apos;s calendar…
                  </p>
                )}
                {check.status === "free" && (
                  <p className="flex items-center gap-2 text-sm text-free">
                    <CheckCircle2 className="size-4" /> Free for everyone on the shared calendar.
                  </p>
                )}
                {(check.status === "invalid" || check.status === "error") && (
                  <p className="text-sm text-clash">{check.message}</p>
                )}
                {check.status === "conflict" && check.payload && (
                  <ConflictPanel payload={check.payload} zone={tz} onPick={pickSuggestion} />
                )}
              </div>

              <div>
                <label htmlFor="ev-desc" className={label}>
                  Description
                </label>
                <textarea
                  id="ev-desc"
                  rows={3}
                  maxLength={8000}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Agenda, links, notes"
                  className={`${input} resize-y`}
                />
              </div>
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                {editing && (
                  <button
                    type="button"
                    onClick={remove}
                    disabled={saving}
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm transition-colors ${
                      confirmDelete ? "bg-clash text-white" : "text-clash hover:bg-clash-soft"
                    }`}
                  >
                    <Trash2 className="size-4" />
                    {confirmDelete ? "Click again to delete" : "Delete event"}
                  </button>
                )}
                {editing?.html_link && (
                  <a
                    href={editing.html_link}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 rounded-lg px-2 py-2 text-sm text-muted hover:text-text"
                  >
                    <ExternalLink className="size-4" /> Google Calendar
                  </a>
                )}
              </div>
              <div className="flex items-center gap-2">
                <button type="button" onClick={onClose} className="rounded-lg px-4 py-2 text-sm text-muted hover:text-text">
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={saving || !title.trim() || check.status === "invalid" || check.status === "conflict"}
                  className="inline-flex items-center gap-2 rounded-lg bg-focus px-4 py-2 text-sm font-medium text-white shadow-sm transition-opacity hover:opacity-90 disabled:opacity-40"
                >
                  {saving && <Loader2 className="size-4 animate-spin" />}
                  {editing ? "Save changes" : "Book event"}
                </button>
              </div>
            </div>
          </motion.form>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
