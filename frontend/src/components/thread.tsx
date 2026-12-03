"use client";

import { CircleCheck, CircleDashed, Download, Repeat, Sparkles } from "lucide-react";
import { useEffect, useRef } from "react";
import type { Pending } from "@/hooks/use-runs";
import { downloadUrl } from "@/lib/api";
import type { Run } from "@/lib/contracts";
import { CopyButton } from "./copy-button";
import { FileViewer } from "./file-viewer";
import { Markdown } from "./markdown";
import { Working } from "./working";

const formatDate = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
export const isChat = (run: Run) => run.attempts === 0 && !run.plan.trim();   // answered without the team

export function Avatar() {
  return <span className="avatar" aria-hidden><Sparkles size={15} strokeWidth={1.8} /></span>;
}

function Details({ title, body }: { title: string; body: string }) {
  if (!body.trim()) return null;
  return <details className="report-section"><summary>{title}</summary><Markdown content={body} /></details>;
}

function BuildResult({ run }: { run: Run }) {
  const fileCount = Object.keys(run.files).length;
  return <div className="result">
    <div className="run-meta">
      {run.approved
        ? <span className="badge ok"><CircleCheck size={14} /> Approved by reviewer</span>
        : <span className="badge draft"><CircleDashed size={14} /> Draft: not approved</span>}
      <span><Repeat size={13} aria-hidden /> {run.attempts} developer {run.attempts === 1 ? "pass" : "passes"}</span>
      <span>{fileCount} {fileCount === 1 ? "file" : "files"}</span>
      <span>{formatDate(run.createdAt)}</span>
    </div>
    <Markdown content={run.answer} />
    {fileCount > 0 && <FileViewer key={run.id} files={run.files} />}
    <div className="run-actions">
      {fileCount > 0 && <a className="primary-button" href={downloadUrl(run.id)} download><Download size={15} /> Download .zip</a>}
      <span className="run-id"><code>{run.id}</code><CopyButton text={run.id} label="Copy run ID" /></span>
    </div>
    <Details title="Plan" body={run.plan} />
    <Details title="Review" body={run.review} />
  </div>;
}

export function Turn({ run, version }: { run: Run; version: string }) {
  return <section className="turn" id={`turn-${run.id}`} aria-label={`Message ${version}`}>
    <div className="msg user"><div className="bubble user">{run.message}</div></div>
    <div className="msg bot">
      <Avatar />
      <div className="bot-body">
        {isChat(run) ? <><Markdown content={run.answer} /><div className="bot-tools"><CopyButton text={run.answer} label="Copy reply" /></div></> : <BuildResult run={run} />}
      </div>
    </div>
  </section>;
}

// One project = one conversation: every version in order, with the live run at the bottom.
export function Thread({ runs, pending, scrollKey }: { runs: { run: Run; version: string }[]; pending: Pending | null; scrollKey: string }) {
  const end = useRef<HTMLDivElement>(null);
  const eventCount = pending?.events.length ?? 0;
  useEffect(() => {   // follow the conversation like a chat app
    end.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [runs.length, pending?.message, eventCount, scrollKey]);

  return <div className="thread">
    {runs.map(({ run, version }) => <Turn key={run.id} run={run} version={version} />)}
    {pending && <section className="turn" aria-label="Current message">
      <div className="msg user"><div className="bubble user">{pending.message}</div></div>
      <div className="msg bot"><Avatar /><div className="bot-body"><Working pending={pending} /></div></div>
    </section>}
    <div ref={end} className="thread-end" />
  </div>;
}
