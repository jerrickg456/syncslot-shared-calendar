import Link from "next/link";

/** Two offset slots that just touch — back-to-back, never overlapping. */
export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <Link href="/" className="inline-flex items-center gap-2.5" aria-label="SyncSlot home">
      <svg viewBox="0 0 28 28" className="size-7" aria-hidden="true">
        <rect x="3" y="3" width="13" height="11" rx="3" fill="#7C5CFF" />
        <rect x="12" y="14" width="13" height="11" rx="3" fill="#0FA89A" />
      </svg>
      {!compact && <span className="font-display text-lg font-semibold tracking-[-0.01em]">SyncSlot</span>}
    </Link>
  );
}
