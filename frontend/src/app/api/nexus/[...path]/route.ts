import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
// Hobby-tier serverless cap is 60s (Pro allows 300). Streaming chat answers
// from free-tier models complete well inside 60s; raise after upgrading.
export const maxDuration = 60;

/**
 * NeXus BFF proxy — the single bridge between the frontend and the NeXus AI
 * backend at /api/v1/*.
 *
 * Security model:
 * - The backend token (NEXUS_API_TOKEN) lives ONLY in this server-side route;
 *   it is injected into every upstream call as the X-Nexus-Key header and is
 *   never exposed to the browser.
 * - User/workspace isolation headers are forwarded from the client and
 *   defaulted server-side, so per-user chats/memory/knowledge stay separated.
 * - Hop-by-hop, cookie, and client authorization headers are stripped so the
 *   browser session can never leak into the backend.
 *
 * Streaming SSE responses (chat/stream) pass through untouched as a
 * passthrough body stream.
 */
const BACKEND_URL = process.env.NEXUS_BACKEND_URL || "http://127.0.0.1:8002";
const NEXUS_TOKEN = process.env.NEXUS_API_TOKEN || "";

const STRIP_HEADERS = new Set([
  "accept-encoding",
  "authorization",
  "connection",
  "content-length",
  "cookie",
  "host",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
]);

function isStreamableMethod(method: string): boolean {
  return method === "GET" || method === "HEAD";
}

async function proxy(req: NextRequest, ctx: { params: Promise<{ path?: string[] }> }) {
  const { path } = await ctx.params;
  const pathname = Array.isArray(path) ? path.join("/") : "";
  const url = new URL(req.url);
  const target = new URL(
    `${BACKEND_URL}/api/v1/${pathname}${url.search}`,
  );

  const headers = new Headers();
  for (const [key, value] of req.headers.entries()) {
    if (STRIP_HEADERS.has(key.toLowerCase())) continue;
    headers.set(key, value);
  }

  // Server-side identity + auth (never trusts the client for the token).
  headers.set("x-nexus-key", NEXUS_TOKEN);
  headers.set("x-user-id", req.headers.get("x-user-id") || "anonymous");
  headers.set("x-workspace-id", req.headers.get("x-workspace-id") || "default");

  let body: BodyInit | null | undefined;
  if (!isStreamableMethod(req.method)) {
    body = req.body;
  }

  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: req.method,
      headers,
      body,
      // @ts-expect-error -- Node's undici needs duplex for streaming request bodies
      duplex: "half",
      cache: "no-store",
      redirect: "manual",
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Unknown upstream error";
    return NextResponse.json(
      { error: "Nexus backend unreachable", message },
      { status: 502 },
    );
  }

  const responseHeaders = new Headers();
  for (const [key, value] of upstream.headers.entries()) {
    if (STRIP_HEADERS.has(key.toLowerCase())) continue;
    responseHeaders.set(key, value);
  }
  // Keep the stream alive through proxies/CDNs.
  responseHeaders.set("cache-control", "no-store");

  return new NextResponse(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: responseHeaders,
  });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;