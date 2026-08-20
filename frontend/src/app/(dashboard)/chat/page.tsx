"use client";

// ---------------------------------------------------------------------------
// NeXusOmni Unified Chat — the product's primary surface. Talks to the NeXus
// AI backend exclusively through the /api/nexus/* BFF (X-Nexus-Key injected
// server-side; never in the browser).
// ---------------------------------------------------------------------------

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import MarkdownMessage from "../dashboard/playground/components/MarkdownMessage";
import { cn } from "@/shared/utils/cn";
import { loadPrefs } from "@/shared/utils/nexusPrefs";

type Role = "user" | "assistant";

type ChatMessage = {
  role: Role;
  content: string;
  model?: string;
  reason?: string;
  usage?: Record<string, unknown>;
  error?: string;
  streaming?: boolean;
};

type ChatMeta = {
  chat_id: string;
  title?: string;
  created_at?: number;
  updated_at?: number;
};

type CatalogModel = {
  id: string;
  name?: string;
  provider?: string;
  provider_name?: string;
  free_status?: string;
  auth_type?: string;
  capabilities?: string[];
  context_window?: number;
};

const ROUTING_POLICIES = [
  { value: "balanced", label: "Balanced" },
  { value: "free_only", label: "Free Only" },
  { value: "prefer_free", label: "Prefer Free" },
  { value: "best_quality", label: "Best Quality" },
  { value: "fastest", label: "Fastest" },
] as const;

const CAPABILITY_FILTERS = [
  { value: "all", label: "All" },
  { value: "text", label: "Text" },
  { value: "code", label: "Code" },
  { value: "vision", label: "Vision" },
] as const;

const uid = () => crypto.randomUUID();

export default function ChatPage() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chats, setChats] = useState<ChatMeta[]>([]);
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [backendError, setBackendError] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);

  // Settings: routing + retrieval
  const [policy, setPolicy] = useState<string>("balanced");
  const [freeOnly, setFreeOnly] = useState(false);
  const [rtk, setRtk] = useState(true);
  const [memoryOn, setMemoryOn] = useState(false);
  const [knowledgeOn, setKnowledgeOn] = useState(false);
  const [selectedModel, setSelectedModel] = useState<string>("auto");
  const [capabilityFilter, setCapabilityFilter] = useState("all");
  const [catalog, setCatalog] = useState<CatalogModel[]>([]);
  const [catalogLoaded, setCatalogLoaded] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const rtkStatsRef = useRef<Record<string, unknown> | null>(null);

  // ---- hydrate defaults from AI Preferences (post-mount; SSR-safe) -------------
  useEffect(() => {
    const timer = setTimeout(() => {
      const prefs = loadPrefs();
      setPolicy(prefs.policy);
      setFreeOnly(prefs.freeOnly);
      setRtk(prefs.rtk);
      setMemoryOn(prefs.memoryOn);
      setKnowledgeOn(prefs.knowledgeOn);
      setSelectedModel(prefs.preferredModel);
    }, 0);
    return () => clearTimeout(timer);
  }, []);

  // ---- catalog ---------------------------------------------------------------
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch("/api/nexus/models");
        if (!res.ok) throw new Error(`catalog ${res.status}`);
        const data = await res.json();
        if (!cancelled) {
          setCatalog(Array.isArray(data.data) ? data.data : []);
        }
      } catch {
        // backend down — chat still works in mock/limited mode
      } finally {
        if (!cancelled) setCatalogLoaded(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // ---- history ----------------------------------------------------------------
  const refreshChats = useCallback(async () => {
    try {
      const res = await fetch("/api/nexus/chats");
      if (!res.ok) return;
      const data = await res.json();
      if (Array.isArray(data.chats)) setChats(data.chats);
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    void refreshChats();
  }, [refreshChats]);

  const openChat = useCallback(async (chatId: string) => {
    try {
      const res = await fetch(`/api/nexus/chats/${chatId}`);
      if (!res.ok) return;
      const data = await res.json();
      const loaded: ChatMessage[] = Array.isArray(data.messages)
        ? data.messages.map((m: ChatMessage) => ({ ...m, streaming: false }))
        : [];
      setMessages(loaded);
      setActiveChatId(chatId);
      setWarnings([]);
      setBackendError(null);
      setShowHistory(false);
    } catch {
      /* ignore */
    }
  }, []);

  const deleteChat = useCallback(
    async (chatId: string) => {
      try {
        await fetch(`/api/nexus/chats/${chatId}`, { method: "DELETE" });
        setChats((prev) => prev.filter((c) => c.chat_id !== chatId));
        if (activeChatId === chatId) {
          setActiveChatId(null);
          setMessages([]);
        }
      } catch {
        /* ignore */
      }
    },
    [activeChatId],
  );

  const newChat = useCallback(() => {
    abortRef.current?.abort();
    setActiveChatId(null);
    setMessages([]);
    setWarnings([]);
    setBackendError(null);
    setStreaming(false);
  }, []);

  // ---- streaming --------------------------------------------------------------
  /** Patch the last (assistant placeholder) message in state. */
  const patchLastAssistant = useCallback((patch: Partial<ChatMessage>) => {
    setMessages((prev) =>
      prev.map((m, i) => (i === prev.length - 1 ? { ...m, ...patch } : m)),
    );
  }, []);

  const appendText = useCallback((text: string) => {
    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (!last || last.role !== "assistant") return prev;
      return prev.map((m, i) => (i === prev.length - 1 ? { ...m, content: m.content + text } : m));
    });
  }, []);

  const failLastAssistant = useCallback((error: string) => {
    setBackendError(error);
    patchLastAssistant({ streaming: false, error });
    setStreaming(false);
  }, [patchLastAssistant]);

  const handleEvent = useCallback(
    (payload: string) => {
      if (payload === "[DONE]") return;
      let evt: { type?: string; [k: string]: unknown };
      try {
        evt = JSON.parse(payload);
      } catch {
        return;
      }
      switch (evt.type) {
        case "content":
          if (typeof evt.text === "string") appendText(evt.text);
          break;
        case "routing":
          patchLastAssistant({
            model: typeof evt.model === "string" ? evt.model : undefined,
            reason: typeof evt.reason === "string" ? evt.reason : undefined,
          });
          break;
        case "rtk_stats":
          rtkStatsRef.current = evt;
          break;
        case "usage":
          patchLastAssistant({ usage: evt });
          break;
        case "warning":
          if (typeof evt.message === "string") {
            setWarnings((w) => [...w, evt.message as string]);
          }
          break;
        case "error":
          if (typeof evt.message === "string") failLastAssistant(evt.message as string);
          break;
        default:
          break;
      }
    },
    [appendText, patchLastAssistant, failLastAssistant],
  );

  const streamCompletion = useCallback(
    async (content: string, chatId: string) => {
      abortRef.current?.abort(); // stop any previous turn
      const controller = new AbortController();
      abortRef.current = controller;

      setBackendError(null);
      setWarnings([]);
      setStreaming(true);

      const routingPolicy = freeOnly ? "free_only" : policy;

      setMessages((prev) => [
        ...prev,
        { role: "user", content },
        { role: "assistant", content: "", streaming: true },
      ]);

      try {
        const res = await fetch("/api/nexus/chat/stream", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({
            content,
            chat_id: chatId,
            preferred_model: selectedModel === "auto" ? null : selectedModel,
            routing_policy: routingPolicy,
            rtk_enabled: rtk,
            memory_enabled: memoryOn,
            memory_extract: memoryOn,
            use_knowledge_base: knowledgeOn,
          }),
        });

        if (!res.ok || !res.body) {
          let detail = `Backend error (${res.status})`;
          try {
            const body = await res.json();
            if (typeof body?.detail === "string") detail = body.detail;
          } catch {
            /* non-json body */
          }
          failLastAssistant(detail);
          return;
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          // SSE frames are separated by blank lines; parse per frame, not per
          // network packet (a single packet can carry many frames).
          let frameStart = 0;
          let frameEnd: number;
          while ((frameEnd = buffer.indexOf("\n\n", frameStart)) !== -1) {
            const frame = buffer.slice(frameStart, frameEnd);
            frameStart = frameEnd + 2;
            for (const line of frame.split("\n")) {
              if (line.startsWith("data: ")) handleEvent(line.slice(6).trim());
            }
          }
          buffer = buffer.slice(frameStart);
        }
        // trailing frame without a final blank line
        for (const line of buffer.split("\n")) {
          if (line.startsWith("data: ")) handleEvent(line.slice(6).trim());
        }
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          failLastAssistant((err as Error).message || "Request failed");
        } else {
          // user pressed Stop — keep the partial answer
          patchLastAssistant({ streaming: false });
          setStreaming(false);
        }
      } finally {
        setStreaming(false);
        abortRef.current = null;
        void refreshChats();
      }
    },
    [
      freeOnly,
      policy,
      rtk,
      memoryOn,
      knowledgeOn,
      selectedModel,
      handleEvent,
      patchLastAssistant,
      failLastAssistant,
      refreshChats,
    ],
  );

  const send = useCallback(() => {
    const content = input.trim();
    if (!content || streaming) return;
    const chatId = activeChatId || uid();
    setInput("");
    setActiveChatId(chatId);
    void streamCompletion(content, chatId);
  }, [input, streaming, activeChatId, streamCompletion]);

  const stop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const regenerate = useCallback(() => {
    if (streaming) return;
    const lastUser = [...messages].reverse().find((m) => m.role === "user");
    if (!lastUser) return;
    setMessages((prev) => prev.slice(0, -1)); // drop previous answer
    const chatId = activeChatId || uid();
    setActiveChatId(chatId);
    void streamCompletion(lastUser.content, chatId);
  }, [streaming, messages, activeChatId, streamCompletion]);

  const copyMessage = useCallback((content: string) => {
    void navigator.clipboard?.writeText(content).catch(() => undefined);
  }, []);

  // ---- derived model list -----------------------------------------------------
  const modelGroups = useMemo(() => {
    const free: CatalogModel[] = [];
    const paid: CatalogModel[] = [];
    for (const m of catalog) {
      const caps = m.capabilities ?? [];
      const matchCap =
        capabilityFilter === "all" ||
        (capabilityFilter === "text" && !caps.includes("vision")) ||
        caps.includes(capabilityFilter);
      if (!matchCap) continue;
      if (m.free_status === "free") free.push(m);
      else paid.push(m);
    }
    return { free, paid };
  }, [catalog, capabilityFilter]);

  // ---- layout -----------------------------------------------------------------
  return (
    <div className="flex h-full min-h-0 w-full bg-bg">
      {/* History sidebar */}
      {showHistory && (
        <aside className="flex w-64 shrink-0 flex-col border-e border-border bg-surface/60 backdrop-blur-sm">
          <div className="flex items-center justify-between border-b border-border px-3 py-2">
            <h2 className="text-sm font-semibold text-text-main">History</h2>
            <button
              onClick={() => setShowHistory(false)}
              className="rounded-md p-1 text-text-muted hover:bg-black/5 hover:text-text-main dark:hover:bg-white/5"
              aria-label="Close history"
            >
              <span className="material-symbols-outlined text-[18px]">close</span>
            </button>
          </div>
          <div className="custom-scrollbar min-h-0 flex-1 space-y-1 overflow-y-auto p-2">
            {chats.length === 0 && (
              <p className="px-2 py-3 text-xs text-text-muted/70">No conversations yet.</p>
            )}
            {chats.map((c) => (
              <div
                key={c.chat_id}
                className={cn(
                  "group flex cursor-pointer items-center gap-1 rounded-lg px-2 py-1.5 text-xs hover:bg-black/5 dark:hover:bg-white/5",
                  c.chat_id === activeChatId && "bg-primary/10 text-text-main",
                )}
                onClick={() => void openChat(c.chat_id)}
              >
                <span className="material-symbols-outlined shrink-0 text-[14px] text-text-muted">
                  chat_bubble_outline
                </span>
                <span className="min-w-0 flex-1 truncate text-text-main">{c.title || c.chat_id}</span>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    void deleteChat(c.chat_id);
                  }}
                  className="rounded p-0.5 text-text-muted opacity-0 hover:text-error group-hover:opacity-100"
                  aria-label="Delete chat"
                >
                  <span className="material-symbols-outlined text-[14px]">delete</span>
                </button>
              </div>
            ))}
          </div>
          <div className="border-t border-border p-2">
            <button
              onClick={newChat}
              className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-primary px-2 py-1.5 text-xs font-semibold text-white hover:bg-primary-hover"
            >
              <span className="material-symbols-outlined text-[14px]">add_comment</span>
              New chat
            </button>
          </div>
        </aside>
      )}

      {/* Main column */}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {/* Toolbar */}
        <div className="flex flex-wrap items-center gap-2 border-b border-border bg-surface/40 px-4 py-2">
          <button
            onClick={() => setShowHistory((v) => !v)}
            className={cn(
              "flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-text-main hover:bg-black/5 dark:hover:bg-white/5",
              showHistory && "bg-primary/10",
            )}
          >
            <span className="material-symbols-outlined text-[15px]">history</span>
            History
          </button>

          <select
            value={selectedModel}
            onChange={(e) => setSelectedModel(e.target.value)}
            className="h-8 max-w-56 rounded-lg border border-border bg-surface px-2 text-xs text-text-main outline-none focus:border-primary"
            title="Preferred model (Auto = smart routing)"
          >
            <option value="auto">Auto — smart routing</option>
            <optgroup label="Free models">
              {modelGroups.free.slice(0, 40).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name || m.id}
                </option>
              ))}
              {modelGroups.free.length === 0 && <option disabled>No free models</option>}
            </optgroup>
            <optgroup label="Paid models">
              {modelGroups.paid.slice(0, 40).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name || m.id}
                </option>
              ))}
              {modelGroups.paid.length === 0 && <option disabled>No paid models</option>}
            </optgroup>
          </select>

          <div className="flex items-center gap-1 rounded-lg border border-border px-1.5 py-1">
            {CAPABILITY_FILTERS.map((f) => (
              <button
                key={f.value}
                onClick={() => setCapabilityFilter(f.value)}
                className={cn(
                  "rounded-md px-2 py-0.5 text-[11px] font-medium text-text-muted hover:text-text-main",
                  capabilityFilter === f.value && "bg-primary/10 text-primary",
                )}
              >
                {f.label}
              </button>
            ))}
          </div>

          <div className="ms-auto flex items-center gap-3">
            <label
              className="flex cursor-pointer items-center gap-1.5 text-xs text-text-muted"
              title="Compress prompts with RTK (saves tokens)"
            >
              <input
                type="checkbox"
                checked={rtk}
                onChange={(e) => setRtk(e.target.checked)}
                className="accent-primary"
              />
              RTK
            </label>
            <label
              className="flex cursor-pointer items-center gap-1.5 text-xs text-text-muted"
              title="Never use paid models"
            >
              <input
                type="checkbox"
                checked={freeOnly}
                onChange={(e) => setFreeOnly(e.target.checked)}
                className="accent-primary"
              />
              <span className={cn(freeOnly && "font-semibold text-success")}>Free Only</span>
            </label>
            <label
              className="flex cursor-pointer items-center gap-1.5 text-xs text-text-muted"
              title="Recall saved memories about you"
            >
              <input
                type="checkbox"
                checked={memoryOn}
                onChange={(e) => setMemoryOn(e.target.checked)}
                className="accent-primary"
              />
              Memory
            </label>
            <label
              className="flex cursor-pointer items-center gap-1.5 text-xs text-text-muted"
              title="Ground answers in your knowledge base"
            >
              <input
                type="checkbox"
                checked={knowledgeOn}
                onChange={(e) => setKnowledgeOn(e.target.checked)}
                className="accent-primary"
              />
              Knowledge
            </label>
            <select
              value={policy}
              onChange={(e) => setPolicy(e.target.value)}
              className="h-8 rounded-lg border border-border bg-surface px-2 text-xs text-text-main outline-none focus:border-primary"
              title="Routing policy"
              disabled={freeOnly}
            >
              {ROUTING_POLICIES.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Backend error banner */}
        {backendError && (
          <div className="mx-4 mt-3 flex items-start gap-2 rounded-lg border border-error/30 bg-error/10 px-3 py-2 text-xs text-error">
            <span className="material-symbols-outlined text-[16px]">error</span>
            <span className="min-w-0 flex-1 break-words">{backendError}</span>
            <button
              onClick={() => setBackendError(null)}
              className="rounded p-0.5 hover:bg-black/5 dark:hover:bg-white/5"
              aria-label="Dismiss"
            >
              <span className="material-symbols-outlined text-[14px]">close</span>
            </button>
          </div>
        )}

        {/* Warnings */}
        {warnings.length > 0 && (
          <div className="mx-4 mt-3 space-y-1">
            {warnings.map((w, i) => (
              <div
                key={i}
                className="flex items-start gap-2 rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning"
              >
                <span className="material-symbols-outlined text-[15px]">warning</span>
                <span>{w}</span>
              </div>
            ))}
          </div>
        )}

        {/* Messages */}
        <div className="custom-scrollbar min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto flex max-w-3xl flex-col gap-4 px-4 py-6">
            {messages.length === 0 && !streaming && (
              <div className="flex flex-col items-center justify-center gap-2 py-24 text-center">
                <div className="flex size-12 items-center justify-center rounded-2xl bg-linear-to-br from-primary to-accent-light shadow-warm">
                  <span className="material-symbols-outlined text-[24px] text-white">auto_awesome</span>
                </div>
                <h1 className="text-lg font-semibold tracking-tight text-text-main">NeXus Chat</h1>
                <p className="max-w-md text-sm text-text-muted">
                  Ask anything — coding, writing, research, math. NeXus routes your request to the
                  best model for the job.
                </p>
              </div>
            )}
            {messages.map((m, idx) => (
              <MessageBubble
                key={idx}
                message={m}
                streaming={streaming}
                onCopy={copyMessage}
                isLast={idx === messages.length - 1}
              />
            ))}
          </div>
        </div>

        {/* Composer */}
        <div className="border-t border-border bg-surface/40 px-4 py-3">
          <div className="mx-auto max-w-3xl">
            <div className="flex items-end gap-2 rounded-2xl border border-border bg-surface p-2 shadow-soft focus-within:border-primary">
              <textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    send();
                  }
                }}
                rows={1}
                placeholder="Message NeXus… (Enter to send, Shift+Enter for newline)"
                className="max-h-40 min-h-[36px] flex-1 resize-none bg-transparent px-2 py-1.5 text-sm text-text-main outline-none placeholder:text-text-muted/60"
                disabled={streaming}
              />
              {streaming ? (
                <button
                  onClick={stop}
                  className="flex items-center gap-1.5 rounded-xl bg-error px-3 py-2 text-xs font-semibold text-white hover:opacity-90"
                >
                  <span className="material-symbols-outlined text-[15px]">stop</span>
                  Stop
                </button>
              ) : (
                <button
                  onClick={send}
                  disabled={!input.trim()}
                  className="flex items-center gap-1.5 rounded-xl bg-primary px-3 py-2 text-xs font-semibold text-white hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Send
                  <span className="material-symbols-outlined text-[14px]">arrow_upward</span>
                </button>
              )}
              {!streaming && messages.some((m) => m.role === "assistant") && (
                <button
                  onClick={regenerate}
                  title="Regenerate last answer"
                  className="flex items-center gap-1 rounded-xl border border-border px-2.5 py-2 text-xs font-medium text-text-muted hover:text-text-main"
                >
                  <span className="material-symbols-outlined text-[15px]">refresh</span>
                </button>
              )}
            </div>
            <p className="mt-1.5 text-center text-[10px] text-text-muted/60">
              {catalogLoaded && `Catalog: ${catalog.length} models · `}
              Free Only guarantees no paid models are ever used.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}

function MessageBubble({
  message,
  streaming,
  onCopy,
  isLast,
}: {
  message: ChatMessage;
  streaming: boolean;
  onCopy: (content: string) => void;
  isLast: boolean;
}) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-primary/10 px-4 py-2.5 text-sm text-text-main">
          {message.content}
        </div>
      </div>
    );
  }

  return (
    <div className="group flex flex-col gap-1">
      <div className="max-w-[95%] rounded-2xl rounded-bl-md border border-border bg-surface px-4 py-3 text-sm text-text-main shadow-soft">
        {message.error ? (
          <div className="flex items-start gap-2 text-error">
            <span className="material-symbols-outlined text-[16px]">error_outline</span>
            <span className="break-words">{message.error}</span>
          </div>
        ) : message.streaming && !message.content ? (
          <div className="flex items-center gap-2 text-text-muted">
            <span className="animate-pulse text-xs">NeXus is thinking</span>
            <span className="flex gap-1">
              <span className="size-1.5 animate-bounce rounded-full bg-primary [animation-delay:0ms]" />
              <span className="size-1.5 animate-bounce rounded-full bg-primary [animation-delay:120ms]" />
              <span className="size-1.5 animate-bounce rounded-full bg-primary [animation-delay:240ms]" />
            </span>
          </div>
        ) : (
          <MarkdownMessage content={message.content} />
        )}
        {message.reason && (
          <p className="mt-2 border-t border-border pt-1.5 text-[10px] text-text-muted/70">
            Routed via: {message.model || "auto"} — {message.reason}
          </p>
        )}
        {message.usage && (
          <p className="mt-1 text-[10px] text-text-muted/60">
            {message.usage.model ? `model: ${String(message.usage.model)} · ` : ""}
            {typeof message.usage.prompt_tokens === "number"
              ? `in: ${message.usage.prompt_tokens} · `
              : ""}
            {typeof message.usage.completion_tokens === "number"
              ? `out: ${message.usage.completion_tokens} · `
              : ""}
            {typeof message.usage.estimated_cost_usd === "number"
              ? `$${Number(message.usage.estimated_cost_usd).toFixed(4)} · `
              : ""}
            {typeof message.usage.total_ms === "number"
              ? `${Math.round(Number(message.usage.total_ms))}ms`
              : ""}
          </p>
        )}
      </div>
      {!message.streaming && !message.error && isLast && message.content && (
        <div className="flex items-center gap-1 ps-1 opacity-0 transition-opacity group-hover:opacity-100">
          <button
            onClick={() => onCopy(message.content)}
            className="flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] text-text-muted hover:text-text-main"
            title="Copy"
          >
            <span className="material-symbols-outlined text-[13px]">content_copy</span>
            Copy
          </button>
        </div>
      )}
    </div>
  );
}