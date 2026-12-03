"use client";

import dynamic from "next/dynamic";
import { Logo } from "@/components/Logo";

// Rendered only in the browser: it depends on the signed-in user's token and the current time.
const CalendarScreen = dynamic(() => import("@/components/screens/CalendarScreen"), {
  ssr: false,
  loading: () => (
    <main className="flex min-h-screen items-center justify-center">
      <Logo />
    </main>
  ),
});

export default function Page() {
  return <CalendarScreen />;
}
