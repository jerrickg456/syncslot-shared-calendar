"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { DateTime } from "luxon";
import {
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Columns3,
  ExternalLink,
  LogOut,
  Plus,
  RefreshCw,
  Sparkles,
  Square,
} from "lucide-react";
import ClickSpark from "@/components/reactbits/ClickSpark";
import Dock, { type DockItemData } from "@/components/reactbits/Dock";
import ShinyText from "@/components/reactbits/ShinyText";
import { Logo } from "@/components/Logo";
import { useToast } from "@/components/Toaster";
import { WeekGrid } from "@/components/calendar/WeekGrid";
import { EventModal, type ModalState } from "@/components/calendar/EventModal";
import { ActivityFeed, MiniMonth, People } from "@/components/calendar/Rail";
import { useSession } from "@/hooks/useSession";
import { useLiveEvents } from "@/hooks/useLiveEvents";
import { api, type Activity, type CalEvent, type CalendarInfo, type Me } from "@/lib/api";
import { allZones, browserZone, canonicalZone, dt, fmtRange, startOfWeek, zoneShort } from "@/lib/time";

function useIsNarrow() {
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 767px)");
    const set = () => setNarrow(mq.matches);
    set();
    mq.addEventListener("change", set);
    return () => mq.removeEventListener("change", set);
  }, []);
  return narrow;
}

function SyncStatus({ lastSynced, error }: { lastSynced: number | null; error: string | null }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);
  if (error)
    return <span className="rounded-full bg-clash-soft px-3 py-1 text-xs text-clash">Sync paused: {error}</span>;
  if (!lastSynced) return <span className="text-xs text-faint">Connecting…</span>;
  const s = Math.max(0, Math.round((now - lastSynced) / 1000));
  return (
    <span
      className="flex items-center gap-1.5 rounded-full border border-line bg-white px-3 py-1 text-xs text-muted"
      title="Refreshes every 4 seconds"
    >
      <span className="live-dot size-1.5 rounded-full bg-free" />
      <ShinyText text="Live" color="#12a150" shineColor="#9be7b9" speed={2.5} className="font-medium" />
      <span className="tabular">· {s < 2 ? "synced now" : `synced ${s}s ago`}</span>
    </span>
  );
}

export default function CalendarScreen() {
  const router = useRouter();
  const toast = useToast();
  const { me, setMe, status, signOut } = useSession();
  const narrow = useIsNarrow();

  const [zone, setZone] = useState("Asia/Kolkata");
  const [viewPref, setViewPref] = useState<"week" | "day">("week");
  const view = narrow ? "day" : viewPref;
  const [anchor, setAnchor] = useState(() => DateTime.fromISO("2000-01-01"));
  const [modal, setModal] = useState<ModalState>(null);
  const [users, setUsers] = useState<Me[]>([]);
  const [activity, setActivity] = useState<Activity[]>([]);
  const [calendar, setCalendar] = useState<CalendarInfo | null>(null);
  const [spinning, setSpinning] = useState(false);
  const zones = useMemo(() => allZones(), []);

  useEffect(() => {
    if (status === "signed-out") router.replace("/");
  }, [status, router]);

  // Adopt the user's saved zone (or the browser's) once we know who they are.
  const meLoaded = !!me;
  const savedZone = me?.timezone;
  useEffect(() => {
    if (!meLoaded) return;
    const z = canonicalZone(savedZone || browserZone());
    setZone(z);
    setAnchor((a) => (a.year > 2000 ? DateTime.fromISO(a.toISODate()!, { zone: z }) : DateTime.now().setZone(z).startOf("day")));
  }, [meLoaded, savedZone]);

  const days = useMemo(() => {
    const first = view === "week" ? startOfWeek(anchor) : anchor.startOf("day");
    return Array.from({ length: view === "week" ? 7 : 1 }, (_, i) => first.plus({ days: i }));
  }, [anchor, view]);
  const rangeStart = days[0].toISO()!;
  const rangeEnd = days[days.length - 1].plus({ days: 1 }).toISO()!;
  const ready = status === "signed-in" && anchor.year > 2000;

  const live = useLiveEvents(rangeStart, rangeEnd, ready);

  const loadSide = useCallback(async () => {
    try {
      const [u, a] = await Promise.all([api<Me[]>("/users"), api<Activity[]>("/activity", { params: { limit: "30" } })]);
      setUsers(u);
      setActivity(a);
    } catch {
      /* non-critical */
    }
  }, []);

  useEffect(() => {
    if (status !== "signed-in") return;
    loadSide();
    api<CalendarInfo>("/calendar").then(setCalendar).catch(() => {});
    const id = window.setInterval(loadSide, 6000);
    return () => window.clearInterval(id);
  }, [status, loadSide]);

  // When polling finds new/changed events, refresh the activity feed right away.
  useEffect(() => {
    if (live.arrived.size) loadSide();
  }, [live.arrived, loadSide]);

  const busyDays = useMemo(() => new Set(live.events.map((e) => dt(e.start, zone).toISODate()!)), [live.events, zone]);

  const changeZone = async (z: string) => {
    setZone(z);
    setAnchor((a) => DateTime.fromISO(a.toISODate()!, { zone: z }));
    try {
      setMe(await api<Me>("/me", { method: "PATCH", body: { timezone: z } }));
    } catch {
      /* keep local choice */
    }
  };

  const move = (dir: -1 | 1) => setAnchor((a) => a.plus({ days: dir * (view === "week" ? 7 : 1) }));
  const goToday = () => setAnchor(DateTime.now().setZone(zone).startOf("day"));

  const manualRefresh = async () => {
    setSpinning(true);
    await Promise.all([live.refresh(), loadSide()]);
    window.setTimeout(() => setSpinning(false), 500);
    toast("Calendar refreshed.", "info");
  };

  const openCreate = (start?: DateTime) => {
    const s = start ?? DateTime.now().setZone(zone).plus({ hours: 1 }).startOf("hour");
    setModal({ mode: "create", start: s, end: s.plus({ hours: 1 }) });
  };

  const workStart = parseInt(calendar?.working_hours.start ?? "09", 10);
  const workEnd = parseInt(calendar?.working_hours.end ?? "18", 10);

  const title =
    view === "week"
      ? days[0].hasSame(days[6], "month")
        ? days[0].toFormat("LLLL yyyy")
        : `${days[0].toFormat("LLL")} – ${days[6].toFormat("LLL yyyy")}`
      : anchor.toFormat("cccc, d LLLL");

  const dockItems: DockItemData[] = [
    { icon: <Plus className="size-5" />, label: "New event", onClick: () => openCreate(), active: !!modal },
    { icon: <CalendarDays className="size-5" />, label: "Today", onClick: goToday },
    { separator: true },
    ...(!narrow
      ? [
          { icon: <Square className="size-5" />, label: "Day view", onClick: () => setViewPref("day"), active: view === "day" },
          { icon: <Columns3 className="size-5" />, label: "Week view", onClick: () => setViewPref("week"), active: view === "week" },
        ]
      : []),
    {
      icon: <RefreshCw className={`size-5 ${spinning ? "animate-spin" : ""}`} />,
      label: "Refresh now",
      onClick: manualRefresh,
    },
    { separator: true },
    { icon: <Sparkles className="size-5" />, label: "Connect Claude", onClick: () => router.push("/connect") },
    {
      icon: <ExternalLink className="size-5" />,
      label: "Open Google Calendar",
      onClick: () => window.open("https://calendar.google.com/calendar/r", "_blank", "noopener"),
    },
    { icon: <LogOut className="size-5" />, label: "Sign out", onClick: signOut },
  ];

  if (status !== "signed-in" || !me || !ready) {
    return (
      <main className="flex min-h-screen items-center justify-center">
        <Logo />
      </main>
    );
  }

  return (
    <ClickSpark sparkColor={["#3b5bdb", "#7C5CFF", "#0FA89A"]} sparkCount={7} sparkRadius={18} duration={420}>
      <div className="relative flex h-dvh flex-col bg-ink">
        {/* Top bar */}
        <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-white px-4 py-2.5 md:px-5">
          <Logo compact={narrow} />
          <div className="mx-1 hidden h-6 w-px bg-line md:block" />
          <div className="flex items-center gap-1">
            <button
              onClick={goToday}
              className="rounded-full border border-line px-4 py-1.5 text-sm font-medium hover:bg-surface-2"
            >
              Today
            </button>
            <button onClick={() => move(-1)} className="rounded-full p-1.5 text-muted hover:bg-surface-2 hover:text-text" aria-label="Previous">
              <ChevronLeft className="size-5" />
            </button>
            <button onClick={() => move(1)} className="rounded-full p-1.5 text-muted hover:bg-surface-2 hover:text-text" aria-label="Next">
              <ChevronRight className="size-5" />
            </button>
            <h1 className="ml-2 font-display text-lg font-semibold whitespace-nowrap md:text-[22px]">{title}</h1>
          </div>

          <div className="ml-auto flex flex-wrap items-center gap-2.5">
            <div className="hidden md:block">
              <SyncStatus lastSynced={live.lastSynced} error={live.error} />
            </div>
            <label className="sr-only" htmlFor="zone">
              Time zone
            </label>
            <select
              id="zone"
              value={zone}
              onChange={(e) => changeZone(e.target.value)}
              className="max-w-[11rem] rounded-full border border-line bg-white px-3 py-1.5 text-sm text-text hover:bg-surface-2"
              title="Show times in this zone"
            >
              {zones.map((z) => (
                <option key={z} value={z}>
                  {zoneShort(z)} · {z.replace(/_/g, " ")}
                </option>
              ))}
            </select>
            <button
              onClick={() => openCreate()}
              className="inline-flex items-center gap-1.5 rounded-full bg-focus px-4 py-1.5 text-sm font-medium text-white shadow-sm hover:opacity-90"
            >
              <Plus className="size-4" /> New event
            </button>
            <span
              className="hidden size-8 items-center justify-center rounded-full text-xs font-semibold text-white ring-2 ring-white sm:flex"
              style={{ background: me.color }}
              title={`${me.name} · ${me.email}`}
            >
              {me.name.slice(0, 1).toUpperCase()}
            </span>
          </div>
        </header>

        <div className="flex min-h-0 flex-1">
          {/* Rail */}
          <aside className="scroll-quiet hidden w-[290px] shrink-0 flex-col gap-7 overflow-y-auto border-r border-line bg-white px-5 py-5 pb-28 lg:flex">
            <MiniMonth anchor={anchor} view={view} busyDays={busyDays} onPick={(d) => setAnchor(d.setZone(zone).startOf("day"))} />
            <People users={users} me={me} events={live.events} />
            <div>
              <h3 className="mb-2 text-xs font-semibold text-muted">Recent changes</h3>
              <ActivityFeed items={activity} zone={zone} />
            </div>
          </aside>

          {/* Calendar */}
          <main className="relative min-w-0 flex-1">
            {live.loading && !live.lastSynced ? (
              <div className="flex h-full items-center justify-center text-sm text-muted">Loading the shared calendar…</div>
            ) : (
              <WeekGrid
                days={days}
                zone={zone}
                events={live.events}
                arrived={live.arrived}
                workStart={workStart}
                workEnd={workEnd}
                onSlotClick={openCreate}
                onEventClick={(ev) => setModal({ mode: "edit", event: ev })}
              />
            )}
            {!live.loading && live.events.length === 0 && !live.error && (
              <div className="pointer-events-none absolute inset-x-0 top-1/3 flex justify-center">
                <p className="rounded-xl border border-line bg-white px-5 py-3 text-sm text-muted elev-3">
                  Nothing booked {view === "week" ? "this week" : "today"}. Click any time slot to book it.
                </p>
              </div>
            )}
          </main>
        </div>

        {/* Floating action dock */}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 z-30 h-28">
          <Dock
            items={dockItems}
            theme="light"
            accentColor="#3b5bdb"
            baseItemSize={narrow ? 40 : 46}
            magnification={narrow ? 52 : 66}
            panelHeight={narrow ? 56 : 64}
            className="pointer-events-auto"
          />
        </div>
      </div>

      <EventModal
        state={modal}
        zone={zone}
        onClose={() => setModal(null)}
        onSaved={(ev: CalEvent, verb) => {
          setModal(null);
          live.markArrived(ev.id);
          live.refresh();
          loadSide();
          toast(`${verb} “${ev.title}” for ${fmtRange(ev.start, ev.end, zone)} ${zoneShort(zone)}.`);
        }}
        onDeleted={(ev) => {
          setModal(null);
          live.refresh();
          loadSide();
          toast(`Deleted “${ev.title}”.`);
        }}
      />
    </ClickSpark>
  );
}
