"use client";

import { AlertTriangle, CalendarClock } from "lucide-react";
import ElectricBorder from "@/components/reactbits/ElectricBorder";
import type { ConflictPayload, Suggestion } from "@/lib/api";
import { dt, fmtTime, zoneShort } from "@/lib/time";

type Props = {
  payload: ConflictPayload;
  zone: string;
  onPick: (s: Suggestion) => void;
};

export function ConflictPanel({ payload, zone, onPick }: Props) {
  const first = payload.conflicts[0];
  const who = first?.is_yours ? "your own" : `${first?.owner.name ?? "another person"}'s`;
  const z = zoneShort(zone);
  return (
    <ElectricBorder color="#E5484D" theme="light" borderRadius={14} chaos={0.4} speed={0.7} thickness={1.4} arcs={0} interactive={false}>
      <div className="rounded-[14px] bg-clash-soft p-4" role="alert">
        <div className="flex items-start gap-3">
          <AlertTriangle className="mt-0.5 size-5 shrink-0 text-clash" />
          <div className="min-w-0">
            <p className="font-medium text-[#b42328]">
              This time overlaps {who} booking
              {payload.conflicts.length > 1 ? ` and ${payload.conflicts.length - 1} more` : ""}.
            </p>
            <ul className="mt-2 space-y-1.5 text-sm">
              {payload.conflicts.map((c) => (
                <li key={c.event_id} className="flex items-center gap-2">
                  <span className="size-2 shrink-0 rounded-full" style={{ background: c.owner.color }} />
                  <span className="truncate">
                    <span className="font-medium">{c.title}</span>
                    <span className="text-[#c9474b]">
                      {" "}
                      · {c.is_yours ? "you" : c.owner.name} ·{" "}
                      <span className="tabular">
                        {fmtTime(dt(c.start, zone))} – {fmtTime(dt(c.end, zone))} {z}
                      </span>
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </div>

        {payload.suggestions.length > 0 ? (
          <div className="mt-4">
            <p className="flex items-center gap-1.5 text-xs text-muted">
              <CalendarClock className="size-3.5" />
              Free for everyone{payload.working_hours ? ` within ${payload.working_hours.split(" ")[0]}` : ""} — pick
              one to use it
            </p>
            <div className="mt-2 flex flex-wrap gap-2">
              {payload.suggestions.map((s) => {
                const sd = dt(s.start, zone);
                const ed = dt(s.end, zone);
                return (
                  <button
                    key={s.start}
                    type="button"
                    onClick={() => onPick(s)}
                    className="tabular rounded-full border border-free/30 bg-white px-3 py-1.5 text-sm font-medium text-free shadow-sm transition-colors hover:bg-[#eaf7ef]"
                  >
                    {!s.same_day && <span className="mr-1 text-free/70">{sd.toFormat("ccc d")}</span>}
                    {fmtTime(sd)} – {fmtTime(ed)}
                  </button>
                );
              })}
            </div>
          </div>
        ) : (
          <p className="mt-3 text-sm text-muted">No free slot of this length in working hours this week.</p>
        )}
      </div>
    </ElectricBorder>
  );
}
