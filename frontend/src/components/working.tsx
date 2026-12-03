"use client";

import { Check } from "lucide-react";
import { useEffect, useState } from "react";
import type { Pending } from "@/hooks/use-runs";
import type { Progress } from "@/lib/contracts";
import { ROLES } from "./welcome";

const name = (value: string) => value.charAt(0).toUpperCase() + value.slice(1);

// Turns raw events into readable lines.
function describe(events: Progress[]) {
  const lines: string[] = [];
  let passes = 0;
  for (const e of events) {
    if (e.type === "tool") {
      lines.push(e.name === "write_file" ? `Developer saved ${e.path ?? "a file"}` : `${name(e.agent)} opened ${e.path ?? "a file"}`);
    } else if (e.status === "start") {
      if (e.name === "supervisor") lines.push("Team received your request");
      else if (e.name === "planner") lines.push("Planner is scoping the request");
      else if (e.name === "developer") lines.push(`Developer is writing code (pass ${++passes})`);
      else if (e.name === "reviewer") lines.push("Reviewer is checking the code");
    } else if (e.name === "planner") lines.push("Plan is ready");
    else if (e.name === "developer") lines.push("Code written, sending to review");
    else if (e.name === "reviewer") lines.push(e.approved ? "Reviewer approved the code" : "Reviewer requested changes");
  }
  return lines;
}

export function Working({ pending, revising }: { pending: Pending; revising: string | null }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, []);
  const elapsed = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

  // the latest status per agent decides its node: working, done or not reached yet
  const status = new Map<string, "start" | "done">();
  for (const e of pending.events) if (e.type === "agent") {
    status.set(e.name, e.status);
    if (e.name === "developer" && e.status === "start") status.delete("reviewer");   // a new pass: review again
  }
  const lines = describe(pending.events);

  return <div className="working" data-enter>
    <p className="sr-only" role="status">{lines.at(-1) ?? "The team is working on your request."}</p>
    <p className="eyebrow">{revising ? `Revising ${revising}` : "New project"}</p>
    <h1>{pending.message}</h1>
    <ol className="team-status">
      {ROLES.map(({ icon: Icon, name: role }) => {
        const state = status.get(role.toLowerCase());
        return <li key={role} className={state ?? "idle"} aria-current={state === "start" ? "step" : undefined}>
          <span className="node">{state === "done" ? <Check size={17} aria-hidden /> : <Icon size={17} strokeWidth={1.7} aria-hidden />}</span>
          {role}
        </li>;
      })}
    </ol>
    <p className="muted"><span>Most runs take under two minutes.</span><span className="elapsed">{elapsed}</span></p>
    <ol className="activity" aria-label="Activity">
      {lines.map((line, i) => <li key={i}>{line}</li>)}
    </ol>
  </div>;
}
