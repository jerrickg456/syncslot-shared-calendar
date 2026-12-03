"use client";

import dynamic from "next/dynamic";

// Rendered in the browser: the animated React Bits hero uses randomness and WebGL.
const LandingScreen = dynamic(() => import("@/components/screens/LandingScreen"), {
  ssr: false,
  loading: () => <main className="min-h-screen bg-white" />,
});

export default function Page() {
  return <LandingScreen />;
}
