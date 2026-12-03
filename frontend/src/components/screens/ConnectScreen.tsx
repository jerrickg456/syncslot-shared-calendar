"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, Check, Copy, Download, KeyRound, Mic, PlugZap, Puzzle, Trash2 } from "lucide-react";
import Stepper, { Step } from "@/components/reactbits/Stepper";
import DecryptedText from "@/components/reactbits/DecryptedText";
import BlurText from "@/components/reactbits/BlurText";
import { Logo } from "@/components/Logo";
import { useToast } from "@/components/Toaster";
import { useSession } from "@/hooks/useSession";
import { api, API_URL, type ApiKey } from "@/lib/api";
import { relTime } from "@/lib/time";

function CopyBlock({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(value);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };
  return (
    <div className="relative">
      <pre
        aria-label={label}
        className="scroll-quiet overflow-x-auto rounded-xl border border-line bg-surface-2 p-3.5 pr-12 text-[12.5px] leading-relaxed text-text"
      >
        {value}
      </pre>
      <button
        onClick={copy}
        className="absolute top-2 right-2 rounded-lg border border-line bg-white p-1.5 text-muted shadow-sm hover:text-text"
        aria-label={`Copy ${label}`}
      >
        {copied ? <Check className="size-4 text-free" /> : <Copy className="size-4" />}
      </button>
    </div>
  );
}

function StepHeading({ icon: Icon, color, children }: { icon: typeof KeyRound; color: string; children: React.ReactNode }) {
  return (
    <h2 className="flex items-center gap-2.5 font-display text-xl font-semibold">
      <span className="flex size-9 items-center justify-center rounded-xl" style={{ background: `${color}1f`, color }}>
        <Icon className="size-5" />
      </span>
      {children}
    </h2>
  );
}

export default function ConnectScreen() {
  const router = useRouter();
  const toast = useToast();
  const { me, status } = useSession();
  const [keys, setKeys] = useState<ApiKey[]>([]);
  const [fresh, setFresh] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    if (status === "signed-out") router.replace("/");
  }, [status, router]);

  const load = useCallback(() => api<ApiKey[]>("/api-keys").then(setKeys).catch(() => {}), []);
  useEffect(() => {
    if (status === "signed-in") load();
  }, [status, load]);

  const create = async () => {
    setCreating(true);
    try {
      const res = await api<ApiKey & { key: string }>("/api-keys", { method: "POST", body: { name: "Claude" } });
      setFresh(res.key);
      load();
      toast("Created your key. Copy it now; it won't be shown again.", "info");
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setCreating(false);
    }
  };

  const revoke = async (id: string) => {
    await api(`/api-keys/${id}`, { method: "DELETE" });
    toast("Revoked the key. Claude can no longer use it.");
    load();
  };

  const key = fresh ?? "ssk_…your_key…";
  const connectorUrl = `${API_URL}/mcp?key=${key}`;
  const desktopConfig = JSON.stringify(
    {
      mcpServers: {
        "shared-calendar": {
          command: "python",
          args: ["C:\\path\\to\\repo\\mcp-server\\server.py"],
          env: { SYNCSLOT_API_URL: API_URL, SYNCSLOT_API_KEY: key },
        },
      },
    },
    null,
    2,
  );

  if (!me)
    return (
      <main className="flex min-h-screen items-center justify-center">
        <Logo />
      </main>
    );

  return (
    <main className="min-h-screen bg-ink">
      <header className="border-b border-line bg-white">
        <div className="mx-auto flex max-w-4xl items-center justify-between px-5 py-3">
          <Logo />
          <Link
            href="/calendar"
            className="inline-flex items-center gap-1.5 rounded-full border border-line px-4 py-1.5 text-sm hover:bg-surface-2"
          >
            <ArrowLeft className="size-4" /> Back to calendar
          </Link>
        </div>
      </header>

      <div className="mx-auto max-w-4xl px-5 py-10 md:py-14">
        <BlurText
          text="Connect Claude to the shared calendar"
          animateBy="words"
          delay={70}
          className="font-display text-[clamp(2rem,4vw,2.8rem)] leading-tight font-semibold tracking-[-0.02em]"
        />
        <p className="mt-3 max-w-[40rem] leading-relaxed text-muted">
          Four steps, about two minutes. Claude will book, move and cancel events as{" "}
          <span className="font-medium text-text">{me.name}</span>, follow the same conflict rules as this site, and every
          change will show up on the calendar within seconds.
        </p>

        <div className="mt-10">
          <Stepper
            theme="light"
            accentColor="#3b5bdb"
            width="100%"
            radius={20}
            className="elev-1"
            nextButtonText="Next step"
            backButtonText="Back"
            completeButtonText="Done"
            onFinalStepCompleted={() => toast("You're set. Try a voice command in Claude.")}
            completedContent={
              <div className="py-6 text-center">
                <p className="font-display text-xl font-semibold">You&apos;re connected</p>
                <p className="mt-2 text-sm text-muted">Try “What&apos;s on the shared calendar tomorrow?” in Claude.</p>
                <Link href="/calendar" className="mt-5 inline-flex rounded-full bg-focus px-5 py-2 text-sm font-medium text-white">
                  Open the calendar
                </Link>
              </div>
            }
          >
            <Step title="Create key">
              <div className="py-2">
                <StepHeading icon={KeyRound} color="#3b5bdb">
                  Create your personal key
                </StepHeading>
                <p className="mt-3 text-sm text-muted">
                  The key acts as you. Keep it private and revoke it here if it ever leaks.
                </p>
                {fresh ? (
                  <div className="mt-5">
                    <div className="rounded-xl border border-focus/30 bg-focus-soft p-4">
                      <DecryptedText
                        text={fresh}
                        animateOn="view"
                        sequential
                        revealDirection="start"
                        speed={18}
                        className="font-mono text-[13px] break-all text-text"
                        encryptedClassName="font-mono text-[13px] text-focus"
                        parentClassName="block"
                      />
                    </div>
                    <div className="mt-3 flex flex-wrap items-center gap-3">
                      <button
                        onClick={() => navigator.clipboard.writeText(fresh).then(() => toast("Copied the key."))}
                        className="inline-flex items-center gap-1.5 rounded-full bg-focus px-4 py-1.5 text-sm font-medium text-white"
                      >
                        <Copy className="size-4" /> Copy key
                      </button>
                      <span className="text-xs text-clash">Copy it now. It won&apos;t be shown again.</span>
                    </div>
                  </div>
                ) : (
                  <button
                    onClick={create}
                    disabled={creating}
                    className="mt-5 inline-flex items-center gap-2 rounded-full bg-focus px-5 py-2 text-sm font-medium text-white shadow-sm disabled:opacity-50"
                  >
                    <KeyRound className="size-4" />
                    {creating ? "Creating…" : "Create key"}
                  </button>
                )}
                {keys.length > 0 && (
                  <ul className="mt-6 divide-y divide-line rounded-xl border border-line text-sm">
                    {keys.map((k) => (
                      <li key={k.id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                        <span className="tabular text-muted">
                          <span className="font-mono text-text">{k.prefix}…</span> · created {relTime(k.created_at)}
                          {k.last_used_at ? ` · last used ${relTime(k.last_used_at)}` : " · not used yet"}
                        </span>
                        <button
                          onClick={() => revoke(k.id)}
                          className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-clash hover:bg-clash-soft"
                        >
                          <Trash2 className="size-3.5" /> Revoke
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </Step>

            <Step title="Add connector">
              <div className="py-2">
                <StepHeading icon={PlugZap} color="#7C5CFF">
                  Add the connector to Claude
                </StepHeading>
                <p className="mt-3 text-sm text-muted">
                  In <span className="font-medium text-text">claude.ai</span> or the Claude desktop app open Settings →
                  Connectors → Add custom connector, name it “Shared calendar” and paste this URL.
                </p>
                <div className="mt-4">
                  <CopyBlock value={connectorUrl} label="connector URL" />
                </div>
                <details className="mt-5 rounded-xl border border-line p-4 text-sm">
                  <summary className="cursor-pointer font-medium">Prefer a local server? Use claude_desktop_config.json</summary>
                  <p className="mt-2 text-muted">
                    Run <code className="rounded bg-surface-2 px-1">pip install -r mcp-server/requirements.txt</code>, add
                    this in Claude Desktop → Settings → Developer → Edit config, then restart Claude.
                  </p>
                  <div className="mt-3">
                    <CopyBlock value={desktopConfig} label="Claude Desktop config" />
                  </div>
                </details>
              </div>
            </Step>

            <Step title="Add skill">
              <div className="py-2">
                <StepHeading icon={Puzzle} color="#0FA89A">
                  Add the scheduling skill
                </StepHeading>
                <p className="mt-3 text-sm text-muted">
                  The skill teaches Claude to work out dates like “tomorrow”, say who holds a clashing slot, and offer the
                  free times. In Claude open Settings → Capabilities → Skills → Upload skill.
                </p>
                <a
                  href="/shared-calendar-scheduler.zip"
                  download
                  className="mt-5 inline-flex items-center gap-2 rounded-full border border-line bg-white px-5 py-2 text-sm font-medium shadow-sm hover:bg-surface-2"
                >
                  <Download className="size-4" /> Download skill (.zip)
                </a>
              </div>
            </Step>

            <Step title="Talk to it">
              <div className="py-2">
                <StepHeading icon={Mic} color="#E8930C">
                  Talk to it
                </StepHeading>
                <p className="mt-3 text-sm text-muted">
                  Press <kbd className="rounded border border-line bg-surface-2 px-1.5 text-text">Win</kbd> +{" "}
                  <kbd className="rounded border border-line bg-surface-2 px-1.5 text-text">H</kbd> on Windows (or{" "}
                  <kbd className="rounded border border-line bg-surface-2 px-1.5 text-text">Fn</kbd> twice on a Mac) in
                  Claude&apos;s message box, or tap the mic in the Claude app, then say:
                </p>
                <ul className="mt-4 space-y-2 text-sm">
                  {[
                    "Schedule a 1-hour design sync tomorrow at 3 PM IST.",
                    "Move my architecture review to 4:30 PM today.",
                    "Cancel the design sync tomorrow at 3 PM.",
                  ].map((q) => (
                    <li key={q} className="flex items-center gap-2.5 rounded-xl border border-line bg-surface-2/60 px-4 py-2.5">
                      <Mic className="size-4 shrink-0 text-faint" />“{q}”
                    </li>
                  ))}
                </ul>
              </div>
            </Step>
          </Stepper>
        </div>
      </div>
    </main>
  );
}
