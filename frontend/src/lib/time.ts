import { DateTime } from "luxon";

export const COMMON_ZONES = [
  "Asia/Kolkata",
  "UTC",
  "Europe/London",
  "Europe/Berlin",
  "America/New_York",
  "America/Chicago",
  "America/Los_Angeles",
  "Asia/Dubai",
  "Asia/Singapore",
  "Asia/Tokyo",
  "Australia/Sydney",
];

const LEGACY: Record<string, string> = { "Asia/Calcutta": "Asia/Kolkata", "Asia/Saigon": "Asia/Ho_Chi_Minh", "Asia/Katmandu": "Asia/Kathmandu" };

/** Browsers still report some legacy IANA names (e.g. Asia/Calcutta); show the modern one. */
export function canonicalZone(z: string | null | undefined): string {
  if (!z) return "Asia/Kolkata";
  return LEGACY[z] ?? z;
}

export function browserZone(): string {
  return canonicalZone(Intl.DateTimeFormat().resolvedOptions().timeZone);
}

export function allZones(): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (k: string) => string[] };
  const rest = intl.supportedValuesOf ? intl.supportedValuesOf("timeZone") : [];
  return [...COMMON_ZONES, ...rest.map(canonicalZone).filter((z, i, a) => !COMMON_ZONES.includes(z) && a.indexOf(z) === i)];
}

export function zoneShort(zone: string, at: DateTime = DateTime.now()): string {
  if (zone === "Asia/Kolkata") return "IST";
  const n = at.setZone(zone).offsetNameShort;
  return n || zone;
}

export const dt = (iso: string, zone: string) => DateTime.fromISO(iso, { zone: "utc" }).setZone(zone);

export function fmtTime(d: DateTime): string {
  return d.minute === 0 ? d.toFormat("h a") : d.toFormat("h:mm a");
}

export function fmtRange(startIso: string, endIso: string, zone: string): string {
  const s = dt(startIso, zone);
  const e = dt(endIso, zone);
  const sameDay = s.hasSame(e, "day");
  return sameDay
    ? `${s.toFormat("ccc d LLL")}, ${fmtTime(s)} – ${fmtTime(e)}`
    : `${s.toFormat("ccc d LLL")} ${fmtTime(s)} – ${e.toFormat("ccc d LLL")} ${fmtTime(e)}`;
}

export function startOfWeek(d: DateTime): DateTime {
  return d.startOf("day").minus({ days: d.weekday - 1 }); // Monday
}

export function initials(name: string): string {
  return name
    .replace(/\(.*?\)/g, "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]!.toUpperCase())
    .join("");
}

export function relTime(iso: string): string {
  const diff = DateTime.fromISO(iso).diffNow().negate();
  const s = Math.round(diff.as("seconds"));
  if (s < 10) return "just now";
  if (s < 60) return `${s}s ago`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}h ago`;
  return DateTime.fromISO(iso).toFormat("d LLL");
}
