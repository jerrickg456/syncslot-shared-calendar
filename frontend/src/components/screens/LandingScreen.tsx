"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { CalendarCheck2, Globe2, Mic } from "lucide-react";
import Threads from "@/components/reactbits/Threads";
import BlurText from "@/components/reactbits/BlurText";
import RotatingText from "@/components/reactbits/RotatingText";
import StarBorder from "@/components/reactbits/StarBorder";
import Magnet from "@/components/reactbits/Magnet";
import GlareHover from "@/components/reactbits/GlareHover";
import ElectricBorder from "@/components/reactbits/ElectricBorder";
import SpotlightCard from "@/components/reactbits/SpotlightCard";
import { api, googleLoginUrl, tokenStore } from "@/lib/api";
import { Logo } from "@/components/Logo";

const DEV_LOGIN = process.env.NEXT_PUBLIC_DEV_LOGIN === "true";

function GoogleMark() {
  return (
    <svg viewBox="0 0 48 48" className="size-5" aria-hidden="true">
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.9 1.2 8 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.9 1.2 8 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
    </svg>
  );
}

/** The hero shows the product's defining moment: two bookings colliding, and the way out. */
function CollisionPreview() {
  const hours = ["1 PM", "2 PM", "3 PM", "4 PM"];
  return (
    <GlareHover
      width="100%"
      height="auto"
      background="#ffffff"
      borderRadius="20px"
      borderColor="#e4e7ec"
      glareColor="#3b5bdb"
      glareOpacity={0.12}
      blendMode="normal"
      className="elev-3 max-w-[440px]"
    >
      <div className="w-full p-6">
        <div className="mb-5 flex items-baseline justify-between">
          <span className="font-display text-lg font-semibold">Thursday</span>
          <span className="rounded-full bg-surface-2 px-2.5 py-0.5 text-xs text-muted">India Standard Time</span>
        </div>
        <div className="relative grid grid-cols-[52px_1fr]">
          <div className="flex flex-col">
            {hours.map((h) => (
              <div key={h} className="tabular h-14 -translate-y-2 text-[11px] text-faint">
                {h}
              </div>
            ))}
          </div>
          <div className="relative h-56 border-l border-line">
            {hours.map((h, i) => (
              <div key={h} className="absolute inset-x-0 border-t border-line-soft" style={{ top: i * 56 }} />
            ))}
            <div
              className="absolute right-2 left-[46%] rounded-lg border-l-[3px] px-2.5 py-2 text-xs"
              style={{ top: 84, height: 56, borderColor: "#7C5CFF", background: "#7C5CFF1f" }}
            >
              <div className="font-medium">Architecture review</div>
              <div className="text-muted">Alice · 2:30 – 3:30</div>
            </div>
            <div className="absolute left-2 w-[48%]" style={{ top: 56, height: 56 }}>
              <ElectricBorder
                color="#E5484D"
                theme="light"
                borderRadius={8}
                chaos={0.55}
                speed={0.8}
                thickness={2}
                glow={1}
                intensity={1}
                arcs={0}
                interactive={false}
              >
                <div className="h-14 rounded-lg bg-clash-soft px-2.5 py-2 text-xs">
                  <div className="font-medium">Design sync</div>
                  <div className="text-clash">Bob · 2:00 – 3:00</div>
                </div>
              </ElectricBorder>
            </div>
          </div>
        </div>
        <div className="mt-6 border-t border-line pt-4 text-sm">
          <p className="font-medium text-clash">Overlaps Alice&apos;s booking, 2:30 – 3:30 PM IST</p>
          <p className="mt-1 text-xs text-muted">Free for both of you:</p>
          <div className="mt-2.5 flex flex-wrap gap-2">
            {["1:30 – 2:30 PM", "3:30 – 4:30 PM", "12:30 – 1:30 PM"].map((s) => (
              <span
                key={s}
                className="tabular rounded-full border border-free/30 bg-[#eaf7ef] px-3 py-1 text-xs font-medium text-free"
              >
                {s}
              </span>
            ))}
          </div>
        </div>
      </div>
    </GlareHover>
  );
}

const FEATURES = [
  {
    icon: CalendarCheck2,
    tint: "rgba(124, 92, 255, 0.16)",
    color: "#7C5CFF",
    title: "Writes to Google Calendar as you",
    body: "Every booking lands on the shared calendar under your own name, so Google Calendar and this page always agree on who booked what.",
  },
  {
    icon: Globe2,
    tint: "rgba(15, 168, 154, 0.16)",
    color: "#0FA89A",
    title: "Checks every booking across time zones",
    body: "2 PM in Bengaluru and 8:30 AM in London are the same moment. Back-to-back is fine; overlaps are stopped with free slots inside working hours.",
  },
  {
    icon: Mic,
    tint: "rgba(232, 147, 12, 0.16)",
    color: "#E8930C",
    title: "Works from Claude by voice",
    body: "Connect Claude once, then say “move my architecture review to 4:30”. The change shows up here and in Google Calendar within seconds.",
  },
];

export default function LandingScreen() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (tokenStore.get()) router.replace("/calendar");
    const err = new URLSearchParams(window.location.search).get("error");
    if (err) setError(err);
  }, [router]);

  const devLogin = async (email: string, name: string) => {
    setBusy(true);
    try {
      const res = await api<{ token: string }>("/auth/dev-login", { method: "POST", body: { email, name } });
      tokenStore.set(res.token);
      router.push("/calendar");
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <main className="relative min-h-screen overflow-hidden bg-white">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[78vh] opacity-60">
        <Threads color="#3b5bdb" accentColor="#7c5cff" amplitude={1.2} distance={0.2} lineCount={60} speed={0.35} brightness={1} />
      </div>
      <div className="pointer-events-none absolute inset-x-0 top-[42vh] h-[40vh] bg-gradient-to-b from-transparent to-white" />

      <div className="relative mx-auto flex min-h-screen max-w-6xl flex-col px-6 py-7 md:px-10">
        <header className="flex items-center justify-between">
          <Logo />
          <nav className="flex items-center gap-6 text-sm text-muted">
            <a href="#features" className="hover:text-text">
              Features
            </a>
            <a href={googleLoginUrl("/calendar")} className="rounded-full border border-line bg-white px-4 py-1.5 text-text hover:bg-surface-2">
              Sign in
            </a>
          </nav>
        </header>

        <section className="grid flex-1 items-center gap-14 py-14 md:grid-cols-[1.1fr_1fr] md:py-8">
          <div>
            <span className="inline-flex items-center gap-2 rounded-full border border-line bg-white/80 px-3 py-1 text-xs text-muted backdrop-blur">
              <span className="size-1.5 rounded-full bg-free" /> Live sync with Google Calendar
            </span>
            <BlurText
              text="One shared calendar. Nobody double-booked."
              animateBy="words"
              direction="top"
              delay={90}
              className="mt-5 font-display text-[clamp(2.5rem,5.4vw,4.3rem)] leading-[1.03] font-semibold tracking-[-0.025em] text-text"
            />
            <div className="mt-6 flex max-w-[36rem] flex-wrap items-center gap-x-2 gap-y-2 text-lg text-muted">
              <span>Book a</span>
              <RotatingText
                texts={["design sync", "client call", "1:1", "sprint review", "standup"]}
                mainClassName="overflow-hidden rounded-lg bg-focus px-2.5 py-0.5 font-medium text-white"
                staggerFrom="last"
                staggerDuration={0.02}
                rotationInterval={2200}
                splitLevelClassName="overflow-hidden"
              />
              <span>without stepping on anyone&apos;s time.</span>
            </div>
            <p className="mt-3 max-w-[34rem] leading-relaxed text-muted">
              When two bookings collide, you see who has the slot and get open times you can take in one click.
            </p>

            {error && (
              <p className="mt-6 max-w-[34rem] rounded-xl border border-clash/30 bg-clash-soft px-4 py-3 text-sm text-clash">
                Sign-in didn&apos;t finish: {decodeURIComponent(error)}. Try again and allow calendar access when Google
                asks.
              </p>
            )}

            <div className="mt-9 flex flex-wrap items-center gap-5">
              <Magnet padding={60} magnetStrength={4}>
                <StarBorder
                  as="a"
                  href={googleLoginUrl("/calendar")}
                  theme="light"
                  color="#3b5bdb"
                  radius={14}
                  duration={4}
                  backgroundColor="#1b1f24"
                  textColor="#ffffff"
                  className="inline-flex items-center gap-3 px-6 py-3.5 font-medium"
                >
                  <span className="flex size-7 items-center justify-center rounded-full bg-white">
                    <GoogleMark />
                  </span>
                  Sign in with Google
                </StarBorder>
              </Magnet>
              <span className="text-sm text-faint">Your own Google account. No passwords stored.</span>
            </div>

            {DEV_LOGIN && (
              <div className="mt-6 flex flex-wrap items-center gap-2 text-sm">
                <span className="text-faint">Local demo:</span>
                {[
                  ["alice@example.com", "Alice"],
                  ["bob@example.com", "Bob"],
                ].map(([email, name]) => (
                  <button
                    key={email}
                    disabled={busy}
                    onClick={() => devLogin(email, name)}
                    className="rounded-lg border border-line bg-white px-3 py-1.5 hover:bg-surface-2"
                  >
                    Continue as {name}
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="flex justify-center md:justify-end">
            <CollisionPreview />
          </div>
        </section>

        <section id="features" className="grid gap-5 pt-6 pb-14 md:grid-cols-3">
          {FEATURES.map(({ icon: Icon, tint, color, title, body }) => (
            <SpotlightCard
              key={title}
              theme="light"
              spotlightColor={tint}
              className="rounded-2xl border border-line bg-white p-6 elev-1"
            >
              <span className="flex size-10 items-center justify-center rounded-xl" style={{ background: tint, color }}>
                <Icon className="size-5" />
              </span>
              <h2 className="mt-4 font-display text-[17px] font-semibold">{title}</h2>
              <p className="mt-2 text-sm leading-relaxed text-muted">{body}</p>
            </SpotlightCard>
          ))}
        </section>
      </div>
    </main>
  );
}
