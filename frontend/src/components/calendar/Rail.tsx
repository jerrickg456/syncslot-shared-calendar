"use client";

import { useMemo, useState } from "react";
import { DateTime } from "luxon";
import { ChevronLeft, ChevronRight, CalendarDays, MousePointerClick, Pencil, ShieldAlert, Sparkles, Trash2 } from "lucide-react";
import AnimatedList, { type AnimatedListEntry } from "@/components/reactbits/AnimatedList";
import CountUp from "@/components/reactbits/CountUp";
import type { Activity, CalEvent, Me, Person } from "@/lib/api";
import { initials, relTime, startOfWeek } from "@/lib/time";

export function MiniMonth({
  anchor,
  view,
  busyDays,
  onPick,
}: {
  anchor: DateTime;
  view: "week" | "day";
  busyDays: Set<string>;
  onPick: (d: DateTime) => void;
}) {
  const [month, setMonth] = useState(anchor.startOf("month"));
  const [seen, setSeen] = useState(anchor.toISODate());
  if (seen !== anchor.toISODate()) {
    // follow the main calendar when it moves to another month
    setSeen(anchor.toISODate());
    if (!anchor.hasSame(month, "month")) setMonth(anchor.startOf("month"));
  }
  const gridStart = startOfWeek(month);
  const cells = Array.from({ length: 42 }, (_, i) => gridStart.plus({ days: i }));
  const selStart = view === "week" ? startOfWeek(anchor) : anchor.startOf("day");
  const selEnd = selStart.plus({ days: view === "week" ? 7 : 1 });
  const today = DateTime.now().setZone(anchor.zone);

  return (
    <div>
      <div className="mb-2 flex items-center justify-between">
        <span className="font-display text-[15px] font-semibold">{month.toFormat("LLLL yyyy")}</span>
        <div className="flex">
          <button className="rounded p-1 text-muted hover:text-text" onClick={() => setMonth(month.minus({ months: 1 }))} aria-label="Previous month">
            <ChevronLeft className="size-4" />
          </button>
          <button className="rounded p-1 text-muted hover:text-text" onClick={() => setMonth(month.plus({ months: 1 }))} aria-label="Next month">
            <ChevronRight className="size-4" />
          </button>
        </div>
      </div>
      <div className="grid grid-cols-7 text-center text-[10px] text-faint">
        {["M", "T", "W", "T", "F", "S", "S"].map((d, i) => (
          <span key={i} className="py-1">
            {d}
          </span>
        ))}
      </div>
      <div className="grid grid-cols-7 gap-y-0.5 text-center">
        {cells.map((d) => {
          const inMonth = d.hasSame(month, "month");
          const selected = d >= selStart && d < selEnd;
          const isToday = d.hasSame(today, "day");
          return (
            <button
              key={d.toISODate()}
              onClick={() => onPick(d)}
              className={`tabular relative mx-auto flex size-7 items-center justify-center rounded-md text-xs transition-colors ${
                selected ? "bg-focus-soft text-focus" : inMonth ? "text-text hover:bg-surface-2" : "text-faint/60"
              } ${isToday ? "!bg-focus font-semibold !text-white" : ""}`}
            >
              {d.day}
              {busyDays.has(d.toISODate()!) && <span className="absolute bottom-0.5 size-1 rounded-full bg-focus/60" />}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function People({ users, me, events }: { users: Me[]; me: Me; events: CalEvent[] }) {
  const counts = useMemo(() => {
    const m = new Map<string, number>();
    events.forEach((e) => e.owner.email && m.set(e.owner.email.toLowerCase(), (m.get(e.owner.email.toLowerCase()) || 0) + 1));
    return m;
  }, [events]);
  const external = useMemo(() => {
    const known = new Set(users.map((u) => u.email.toLowerCase()));
    const seen = new Map<string, Person>();
    events.forEach((e) => {
      if (e.owner.email && !known.has(e.owner.email.toLowerCase())) seen.set(e.owner.email.toLowerCase(), e.owner);
    });
    return [...seen.values()];
  }, [users, events]);

  return (
    <div>
      <h3 className="mb-3 text-xs font-semibold text-muted">People on this calendar</h3>
      <ul className="space-y-1.5">
        {[...users.map((u) => ({ name: u.name, email: u.email, color: u.color, picture: u.picture })), ...external.map((p) => ({ name: p.name, email: p.email!, color: p.color, picture: null }))].map(
          (u) => (
            <li key={u.email} className="flex items-center gap-2.5 rounded-lg px-1.5 py-1 text-sm hover:bg-surface-2">
              <span
                className="flex size-7 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold text-white ring-2 ring-white"
                style={{ background: u.color }}
              >
                {initials(u.name)}
              </span>
              <span className="min-w-0 flex-1 truncate">
                {u.name}
                {u.email === me.email && <span className="text-faint"> (you)</span>}
              </span>
              <span className="tabular rounded-full bg-surface-2 px-2 py-0.5 text-xs text-muted">
                <CountUp to={counts.get(u.email.toLowerCase()) || 0} duration={0.8} trigger="load" />
              </span>
            </li>
          ),
        )}
      </ul>
    </div>
  );
}

const ACTION_ICON: Record<string, React.ReactNode> = {
  created: <MousePointerClick className="size-4" />,
  updated: <Pencil className="size-4" />,
  deleted: <Trash2 className="size-4" />,
  conflict_blocked: <ShieldAlert className="size-4 text-clash" />,
};

const VERB: Record<string, string> = {
  created: "booked",
  updated: "changed",
  deleted: "cancelled",
  conflict_blocked: "was stopped from double-booking",
};

const VIA: Record<string, string> = { claude_mcp: "via Claude", web: "on the web", google_calendar: "in Google Calendar" };

export function ActivityFeed({ items, zone }: { items: Activity[]; zone: string }) {
  const entries: AnimatedListEntry[] = items
    .filter((a) => a.action !== "signed_in")
    .slice(0, 25)
    .map((a) => ({
      id: a.id,
      icon:
        a.source === "claude_mcp" && a.action !== "conflict_blocked" ? (
          <Sparkles className="size-4" style={{ color: a.actor.color }} />
        ) : (
          <span style={{ color: a.actor.color }}>{ACTION_ICON[a.action] ?? <CalendarDays className="size-4" />}</span>
        ),
      title: (
        <span className="text-[13px]">
          <span className="font-medium">{a.actor.name}</span> {VERB[a.action] ?? a.action}
        </span>
      ),
      description: [
        a.title ? `“${a.title}”` : null,
        a.start && a.action !== "deleted" ? DateTime.fromISO(a.start).setZone(zone).toFormat("ccc d, h:mm a") : null,
        `${VIA[a.source] ?? ""} · ${relTime(a.at)}`.trim(),
      ]
        .filter(Boolean)
        .join(" · "),
    }));

  if (!entries.length)
    return <p className="text-sm text-faint">Bookings, edits and blocked double-bookings will show up here.</p>;

  return (
    <AnimatedList
      items={entries}
      frame={false}
      theme="light"
      width="100%"
      maxHeight={320}
      renderItem={(item) => {
        const e = item as AnimatedListEntry;
        return (
          <div className="flex min-w-0 items-start gap-2.5">
            <span className="mt-0.5 shrink-0">{e.icon}</span>
            <div className="min-w-0">
              <div className="leading-snug">{e.title}</div>
              <div className="mt-0.5 text-xs leading-snug break-words text-muted">{e.description}</div>
            </div>
          </div>
        );
      }}
      selectOnHover={false}
      enableArrowNavigation={false}
      animation="slide"
      accentColor="#3b5bdb"
      radius={10}
      gap={6}
      displayScrollbar={false}
    />
  );
}
