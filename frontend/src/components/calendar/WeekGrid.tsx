"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { DateTime } from "luxon";
import { CalendarDays, Sparkles } from "lucide-react";
import type { CalEvent } from "@/lib/api";
import { layoutDay } from "@/lib/layout";
import { dt, fmtTime, initials } from "@/lib/time";

const HOUR_H = 52;
const SNAP_MIN = 30;

type Props = {
  days: DateTime[];
  zone: string;
  events: CalEvent[];
  arrived: Set<string>;
  workStart: number;
  workEnd: number;
  onSlotClick: (start: DateTime) => void;
  onEventClick: (ev: CalEvent) => void;
};

type Placed = { ev: CalEvent; s: DateTime; e: DateTime; top: number; height: number; clash: boolean };

function SourceIcon({ source }: { source: string }) {
  if (source === "claude_mcp")
    return <Sparkles className="size-3 shrink-0 opacity-80" aria-label="Booked through Claude" />;
  if (source === "google_calendar")
    return <CalendarDays className="size-3 shrink-0 opacity-80" aria-label="Added in Google Calendar" />;
  return null;
}

export function WeekGrid({ days, zone, events, arrived, workStart, workEnd, onSlotClick, onEventClick }: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const [now, setNow] = useState(() => DateTime.now().setZone(zone));

  useEffect(() => {
    const id = window.setInterval(() => setNow(DateTime.now().setZone(zone)), 30_000);
    setNow(DateTime.now().setZone(zone));
    return () => window.clearInterval(id);
  }, [zone]);

  useEffect(() => {
    scroller.current?.scrollTo({ top: Math.max(0, (workStart - 1) * HOUR_H), behavior: "auto" });
  }, [workStart, days.length]);

  const timed = useMemo(() => events.filter((e) => !e.all_day), [events]);
  const allDay = useMemo(() => events.filter((e) => e.all_day), [events]);

  // Overlaps that already exist on the calendar (e.g. made directly in Google Calendar) are flagged.
  const clashIds = useMemo(() => {
    const ids = new Set<string>();
    const blocking = timed.filter((e) => e.blocks_time);
    for (let i = 0; i < blocking.length; i++)
      for (let j = i + 1; j < blocking.length; j++) {
        const a = blocking[i];
        const b = blocking[j];
        if (a.start < b.end && b.start < a.end) {
          ids.add(a.id);
          ids.add(b.id);
        }
      }
    return ids;
  }, [timed]);

  const columns = useMemo(
    () =>
      days.map((day) => {
        const dayStart = day.startOf("day");
        const dayEnd = dayStart.plus({ days: 1 });
        const placed: Placed[] = [];
        for (const ev of timed) {
          const s = dt(ev.start, zone);
          const e = dt(ev.end, zone);
          if (e <= dayStart || s >= dayEnd) continue;
          const cs = s < dayStart ? dayStart : s;
          const ce = e > dayEnd ? dayEnd : e;
          const top = (cs.diff(dayStart, "minutes").minutes / 60) * HOUR_H;
          const height = Math.max(22, (ce.diff(cs, "minutes").minutes / 60) * HOUR_H - 2);
          placed.push({ ev, s, e, top, height, clash: clashIds.has(ev.id) });
        }
        return { day, laid: layoutDay(placed, (p) => p.top, (p) => p.top + p.height) };
      }),
    [days, timed, zone, clashIds],
  );

  const handleColumnClick = (day: DateTime, evt: React.MouseEvent<HTMLDivElement>) => {
    if (evt.target !== evt.currentTarget) return;
    const rect = evt.currentTarget.getBoundingClientRect();
    const minutes = ((evt.clientY - rect.top) / HOUR_H) * 60;
    const snapped = Math.floor(minutes / SNAP_MIN) * SNAP_MIN;
    onSlotClick(day.startOf("day").plus({ minutes: snapped }));
  };

  const today = now.startOf("day");
  const zoneLabel = now.offsetNameShort === "GMT+5:30" ? "IST" : now.offsetNameShort;
  const gridCols = `56px repeat(${days.length}, minmax(0, 1fr))`;

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Day headers */}
      <div className="grid border-b border-line bg-white" style={{ gridTemplateColumns: gridCols }}>
        <div className="flex items-end justify-end px-2 pb-2 text-[10px] text-faint">{zoneLabel}</div>
        {days.map((d) => {
          const isToday = d.hasSame(today, "day");
          return (
            <div key={d.toISODate()} className="flex flex-col items-center gap-1 py-2.5">
              <span className={`text-[11px] font-medium ${isToday ? "text-focus" : "text-muted"}`}>
                {d.toFormat("ccc")}
              </span>
              <span
                className={`font-display tabular flex size-9 items-center justify-center rounded-full text-xl leading-none font-semibold ${
                  isToday ? "bg-focus text-white" : "text-text"
                }`}
              >
                {d.day}
              </span>
            </div>
          );
        })}
      </div>

      {allDay.length > 0 && (
        <div className="grid border-b border-line bg-white py-1" style={{ gridTemplateColumns: gridCols }}>
          <div className="px-2 text-[10px] leading-6 text-faint">all day</div>
          {days.map((d) => (
            <div key={d.toISODate()} className="flex flex-col gap-1 px-1">
              {allDay
                .filter((ev) => {
                  const s = dt(ev.start, zone);
                  const e = dt(ev.end, zone);
                  return s < d.endOf("day") && e > d.startOf("day");
                })
                .map((ev) => (
                  <button
                    key={ev.id}
                    onClick={() => onEventClick(ev)}
                    className="truncate rounded px-2 py-0.5 text-left text-xs"
                    style={{ background: `${ev.owner.color}26`, color: "#1b1f24" }}
                  >
                    {ev.title}
                  </button>
                ))}
            </div>
          ))}
        </div>
      )}

      {/* Time grid */}
      <div ref={scroller} className="scroll-quiet relative min-h-0 flex-1 overflow-y-auto bg-white pb-28">
        <div className="relative grid" style={{ gridTemplateColumns: gridCols, height: HOUR_H * 24 }}>
          <div className="relative">
            {Array.from({ length: 24 }, (_, h) => (
              <div
                key={h}
                className="tabular absolute right-2 -translate-y-1/2 text-[11px] text-faint"
                style={{ top: h * HOUR_H }}
              >
                {h === 0 ? "" : DateTime.fromObject({ hour: h }).toFormat("h a")}
              </div>
            ))}
          </div>

          {columns.map(({ day, laid }) => {
            const isToday = day.hasSame(today, "day");
            return (
              <div
                key={day.toISODate()}
                role="presentation"
                onClick={(e) => handleColumnClick(day, e)}
                className={`relative cursor-cell border-l border-line ${isToday ? "bg-focus-soft/40" : ""}`}
              >
                {/* off-hours shading so working hours (where suggestions live) read at a glance */}
                <div
                  className="pointer-events-none absolute inset-x-0 top-0 bg-[repeating-linear-gradient(135deg,#f4f5f8_0_6px,#fafbfc_6px_12px)]"
                  style={{ height: workStart * HOUR_H }}
                />
                <div
                  className="pointer-events-none absolute inset-x-0 bottom-0 bg-[repeating-linear-gradient(135deg,#f4f5f8_0_6px,#fafbfc_6px_12px)]"
                  style={{ top: workEnd * HOUR_H }}
                />
                {Array.from({ length: 24 }, (_, h) => (
                  <div
                    key={h}
                    className="pointer-events-none absolute inset-x-0 border-t border-line-soft"
                    style={{ top: h * HOUR_H }}
                  />
                ))}

                {laid.map(({ item: p, col, cols }) => {
                  const ev = p.ev;
                  const compact = p.height < 40;
                  const color = ev.owner.color;
                  return (
                    <button
                      key={ev.id + day.toISODate()}
                      onClick={() => onEventClick(ev)}
                      className={`group absolute overflow-hidden rounded-lg border-l-[3px] px-2 py-1 text-left text-xs transition-[box-shadow,transform] hover:z-20 hover:-translate-y-px hover:shadow-[0_6px_16px_-6px_rgba(16,24,40,0.25)] ${
                        arrived.has(ev.id) ? "ev-arrived" : ""
                      } ${p.clash ? "ring-1 ring-clash/80" : ""}`}
                      style={
                        {
                          top: p.top + 1,
                          height: p.height,
                          left: `calc(${(col / cols) * 100}% + 2px)`,
                          width: `calc(${100 / cols}% - 4px)`,
                          borderColor: color,
                          background: ev.is_mine ? `${color}2e` : `${color}1a`,
                          "--ev-color": `${color}aa`,
                        } as React.CSSProperties
                      }
                      title={`${ev.title} — ${ev.owner.name}${p.clash ? " (overlaps another booking)" : ""}`}
                    >
                      <div className="flex items-center gap-1">
                        <span className="truncate font-medium text-text">{ev.title}</span>
                        <SourceIcon source={ev.source} />
                      </div>
                      {!compact && (
                        <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-muted">
                          <span
                            className="inline-flex size-4 shrink-0 items-center justify-center rounded-full text-[8px] font-semibold text-white"
                            style={{ background: color }}
                          >
                            {initials(ev.owner.name)}
                          </span>
                          <span className="tabular truncate">
                            {fmtTime(p.s)} – {fmtTime(p.e)}
                          </span>
                        </div>
                      )}
                    </button>
                  );
                })}

                {isToday && (
                  <div
                    className="pointer-events-none absolute inset-x-0 z-10 flex items-center"
                    style={{ top: (now.diff(today, "minutes").minutes / 60) * HOUR_H }}
                  >
                    <span className="-ml-1.5 size-3 rounded-full border-2 border-white bg-clash" />
                    <span className="h-0.5 flex-1 bg-clash" />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
