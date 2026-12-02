import "server-only";

// Server-only bridge to FastAPI. The browser never sees BACKEND_URL or BACKEND_API_KEY:
// it calls /api/team/..., and this file adds the X-API-KEY header on the server.
// Every call here is SHORT (starting a run and polling are separate requests), so Vercel's
// function time limit and Railway's proxy timeout can no longer kill a long run.
const TIMEOUT_MS = 25_000;

export async function forward(path: string, init?: RequestInit, { raw = false } = {}): Promise<Response> {
  const configured = process.env.BACKEND_URL || "http://localhost:8000";
  let base: URL;
  try {
    base = new URL(configured.endsWith("/") ? configured : `${configured}/`);
    if (!["http:", "https:"].includes(base.protocol)) throw new Error();
  } catch {
    return Response.json({ error: "BACKEND_URL is not a valid http(s) URL." }, { status: 503 });
  }
  try {
    const response = await fetch(new URL(path, base), {
      ...init, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(TIMEOUT_MS),
      headers: { "Content-Type": "application/json", "X-API-KEY": process.env.BACKEND_API_KEY || "" },
    });
    if (!response.ok) {
      // Never pass backend details (stack traces, provider errors) through to the browser.
      const error = response.status === 404 ? "That run doesn’t exist on the backend."
        : response.status === 403 ? "The backend rejected the API key. Check BACKEND_API_KEY on Vercel."
        : response.status === 429 ? "The team is busy or rate limited. Wait a moment and try again."
        : response.status === 422 ? "The backend rejected this request."
        : "The team couldn’t finish this run. Please try again.";
      return Response.json({ error }, { status: response.status >= 500 ? 502 : response.status });
    }
    if (raw) {
      return new Response(response.body, { headers: {
        "Content-Type": response.headers.get("Content-Type") || "application/octet-stream",
        "Content-Disposition": response.headers.get("Content-Disposition") || "attachment",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store, no-transform",
      } });
    }
    return Response.json(await response.json(), { status: response.status, headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    const timedOut = error instanceof Error && ["TimeoutError", "AbortError"].includes(error.name);
    return Response.json({ error: timedOut
      ? "The backend didn’t answer in time. Please try again."
      : "Couldn’t reach the backend. Check BACKEND_URL on Vercel and that Railway is running." },
    { status: timedOut ? 504 : 503 });
  }
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export const isRunId = (value: unknown): value is string => typeof value === "string" && UUID.test(value);
