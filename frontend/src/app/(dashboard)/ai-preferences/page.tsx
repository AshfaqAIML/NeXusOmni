"use client";

import { useEffect, useState, type ReactNode } from "react";
import { cn } from "@/shared/utils/cn";
import {
  DEFAULT_PREFS,
  NEXUS_PREFS_KEY,
  loadPrefs,
  type NexusPrefs,
} from "@/shared/utils/nexusPrefs";

// ---------------------------------------------------------------------------
// NeXusOmni AI Preferences — saved as the default surface for the Unified
// Chat page (see src/shared/utils/nexusPrefs.ts). These are client
// preferences for the chat surface; the backend enforces routing policies,
// security, and cost caps on its side (see /api/v1).
// ---------------------------------------------------------------------------

const ROUTING_POLICIES = [
  { value: "balanced", label: "Balanced", hint: "Quality/speed/cost tradeoff chosen per request." },
  { value: "free_only", label: "Free Only", hint: "Never uses paid models, ever." },
  { value: "prefer_free", label: "Prefer Free", hint: "Uses free models whenever possible, falls back to paid." },
  { value: "best_quality", label: "Best Quality", hint: "Prioritizes the highest-quality response." },
  { value: "fastest", label: "Fastest", hint: "Prioritizes speed over depth." },
] as const;

type CatalogModel = { id: string; name?: string; free_status?: string };

function SectionCard({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section className="rounded-2xl border border-border bg-surface p-5 shadow-soft">
      <h2 className="text-sm font-semibold text-text-main">{title}</h2>
      {hint && <p className="mt-0.5 text-xs text-text-muted">{hint}</p>}
      <div className="mt-4 space-y-3">{children}</div>
    </section>
  );
}

export default function AiPreferencesPage() {
  const [prefs, setPrefs] = useState<NexusPrefs>(DEFAULT_PREFS);
  const [catalog, setCatalog] = useState<CatalogModel[]>([]);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setPrefs(loadPrefs()), 0);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const res = await fetch("/api/nexus/models");
        if (!res.ok) return;
        const data = await res.json();
        if (Array.isArray(data.data)) setCatalog(data.data);
      } catch {
        /* backend unreachable */
      }
    })();
  }, []);

  const set = <K extends keyof NexusPrefs>(key: K, value: NexusPrefs[K]) => {
    setPrefs((p) => ({ ...p, [key]: value }));
    setSaved(false);
  };

  const save = () => {
    try {
      localStorage.setItem(NEXUS_PREFS_KEY, JSON.stringify(prefs));
      setSaved(true);
      setTimeout(() => setSaved(false), 2500);
    } catch {
      /* storage unavailable */
    }
  };

  const freeModels = catalog.filter((m) => m.free_status === "free");
  const paidModels = catalog.filter((m) => m.free_status !== "free");

  return (
    <div className="mx-auto w-full max-w-3xl px-6 py-8">
      <div className="mb-6">
        <h1 className="text-xl font-bold tracking-tight text-text-main">AI Preferences</h1>
        <p className="mt-1 text-sm text-text-muted">
          Defaults for NeXus Chat. Anything you set here becomes the starting state of every new
          conversation — and Free Only is always honored by the backend as a hard guarantee.
        </p>
      </div>

      <div className="space-y-4">
        <SectionCard title="Routing policy" hint="How NeXus picks the model for each request.">
          <div className="grid gap-2 sm:grid-cols-2">
            {ROUTING_POLICIES.map((p) => (
              <button
                key={p.value}
                onClick={() => set("policy", p.value)}
                className={cn(
                  "rounded-xl border border-border px-3 py-2.5 text-start transition-colors hover:bg-black/5 dark:hover:bg-white/5",
                  prefs.policy === p.value && "border-primary/50 bg-primary/10",
                )}
              >
                <span className="text-xs font-semibold text-text-main">{p.label}</span>
                <span className="mt-0.5 block text-[11px] text-text-muted">{p.hint}</span>
              </button>
            ))}
          </div>
          <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-text-main">
            <input
              type="checkbox"
              checked={prefs.freeOnly}
              onChange={(e) => set("freeOnly", e.target.checked)}
              className="accent-primary"
            />
            Default to Free Only — never use paid models. (Overrides the policy above.)
          </label>
        </SectionCard>

        <SectionCard title="Default model" hint="Auto lets the smart router choose per request.">
          <select
            value={prefs.preferredModel}
            onChange={(e) => set("preferredModel", e.target.value)}
            className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-text-main outline-none focus:border-primary"
          >
            <option value="auto">Auto — smart routing</option>
            <optgroup label="Free models">
              {freeModels.slice(0, 40).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name || m.id}
                </option>
              ))}
              {freeModels.length === 0 && <option disabled>No free models in catalog</option>}
            </optgroup>
            <optgroup label="Paid models">
              {paidModels.slice(0, 40).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name || m.id}
                </option>
              ))}
              {paidModels.length === 0 && <option disabled>No paid models in catalog</option>}
            </optgroup>
          </select>
        </SectionCard>

        <SectionCard title="Intelligence features">
          <label className="flex cursor-pointer items-center justify-between gap-2">
            <div>
              <span className="text-xs font-medium text-text-main">RTK prompt compression</span>
              <span className="block text-[11px] text-text-muted">
                Compress prompts with the RTK engine — fewer tokens, lower cost, same meaning.
              </span>
            </div>
            <input
              type="checkbox"
              checked={prefs.rtk}
              onChange={(e) => set("rtk", e.target.checked)}
              className="accent-primary"
            />
          </label>
          <label className="flex cursor-pointer items-center justify-between gap-2">
            <div>
              <span className="text-xs font-medium text-text-main">Memory</span>
              <span className="block text-[11px] text-text-muted">
                Recall facts the assistant has learned about you across conversations.
              </span>
            </div>
            <input
              type="checkbox"
              checked={prefs.memoryOn}
              onChange={(e) => set("memoryOn", e.target.checked)}
              className="accent-primary"
            />
          </label>
          <label className="flex cursor-pointer items-center justify-between gap-2">
            <div>
              <span className="text-xs font-medium text-text-main">Knowledge base</span>
              <span className="block text-[11px] text-text-muted">
                Ground answers in documents you have uploaded (RAG).
              </span>
            </div>
            <input
              type="checkbox"
              checked={prefs.knowledgeOn}
              onChange={(e) => set("knowledgeOn", e.target.checked)}
              className="accent-primary"
            />
          </label>
        </SectionCard>
      </div>

      <div className="mt-6 flex items-center gap-3">
        <button
          onClick={save}
          className="rounded-xl bg-primary px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-primary-hover"
        >
          Save preferences
        </button>
        {saved && <span className="text-xs font-medium text-success">Saved — will apply to new chats.</span>}
        <span className="ms-auto text-[11px] text-text-muted/70">
          API: /api/v1/chat/stream · /api/v1/memory · /api/v1/knowledge
        </span>
      </div>
    </div>
  );
}