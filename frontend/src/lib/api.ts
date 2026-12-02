import { parseRun, type Progress, type Run } from "./contracts";


// Browser -> Next.js proxy (/api/team/...) -> FastAPI. No API key in the browser.
async function open(path: string, init?: RequestInit) {
 let response: Response;
 try {
   response = await fetch(`/api/team/${path}`, { ...init, cache: "no-store" });
 } catch {
   throw new Error("Couldn’t reach the app server. Check your connection.");
 }
 if (!response.ok) {
   const body: unknown = await response.json().catch(() => null);
   const error = body && typeof body === "object" && "error" in body && typeof body.error === "string" ? body.error : null;
   throw new Error(error || "Something went wrong. Please try again.");
 }
 return response;
}


const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
const POLL_MS = 1500;
const MAX_WAIT_MS = 12 * 60_000;   // the backend stops a run after 7 minutes; this is only a safety net


// Starts a run (returns instantly), then polls short requests for progress until it is done.
export async function createRun(message: string, parentId: string | null, onProgress: (event: Progress) => void): Promise<Run> {
  const started = await (await open("chat", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, parent_id: parentId }),
  })).json().catch(() => null);
  const jobId: unknown = started?.job_id;
  if (typeof jobId !== "string") throw new Error("The backend didn’t start the run. Please try again.");

  let after = 0, failures = 0;
  const deadline = Date.now() + MAX_WAIT_MS;
  while (Date.now() < deadline) {
    await sleep(POLL_MS);
    let page: { events?: Record<string, unknown>[]; next?: number } | null;
    try {
      page = await (await open(`jobs/${encodeURIComponent(jobId)}?after=${after}`)).json();
      failures = 0;
    } catch (e) {
      // A flaky network or a Railway restart shouldn't lose a run: retry a few times, then give up.
      if (++failures >= 5) throw e instanceof Error ? e : new Error("Lost the connection during the run. It may not have been saved.");
      continue;
    }
    after = typeof page?.next === "number" ? page.next : after;
    for (const event of page?.events ?? []) {
      if (event.type === "done") return parseRun(event.run);
      if (event.type === "error") throw new Error(String(event.error));
      onProgress(event as unknown as Progress);
    }
  }
  throw new Error("The run is taking too long. It may still finish: check again in a minute.");
}


export const getRun = async (id: string) => parseRun(await (await open(`runs/${encodeURIComponent(id)}`)).json().catch(() => null));


export const downloadUrl = (id: string) => `/api/team/runs/${encodeURIComponent(id)}/download`;


