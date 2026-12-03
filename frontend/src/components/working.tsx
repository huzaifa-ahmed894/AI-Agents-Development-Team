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
      if (e.name === "planner") lines.push("Planner is scoping the request");
      else if (e.name === "developer") lines.push(`Developer is writing code (pass ${++passes})`);
      else if (e.name === "reviewer") lines.push("Reviewer is checking the code");
    } else if (e.name === "planner") lines.push("Plan is ready");
    else if (e.name === "developer") lines.push("Code written, sending to review");
    else if (e.name === "reviewer") lines.push(e.approved ? "Reviewer approved the code" : "Reviewer requested changes");
  }
  return lines;
}

// The assistant's "typing" state: three dots for quick answers, the team stepper once a build starts.
export function Working({ pending }: { pending: Pending }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, []);
  const elapsed = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

  const status = new Map<string, "start" | "done">();
  for (const e of pending.events) if (e.type === "agent") {
    status.set(e.name, e.status);
    if (e.name === "developer" && e.status === "start") status.delete("reviewer");   // a new pass: review again
  }
  const lines = describe(pending.events);
  const teamStarted = ROLES.some((r) => status.has(r.name.toLowerCase()));

  if (!teamStarted) {
    return <div className="typing" role="status" aria-label="The assistant is thinking"><i /><i /><i /></div>;
  }
  return <div className="working">
    <p className="sr-only" role="status">{lines.at(-1) ?? "The team is working on your request."}</p>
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
      {lines.slice(-4).map((line, i) => <li key={`${lines.length}-${i}`}>{line}</li>)}
    </ol>
  </div>;
}
