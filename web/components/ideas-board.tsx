"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type { Idea } from "../lib/papers";
import { API_BASE_URL, BROWSER_IDEAS_URL, IS_STATIC, withProfile } from "../lib/public-storage";
import { MiniMarkdown } from "./mini-markdown";
import { paperHref } from "../lib/paper-url";

const STATUSES = ["new", "exploring", "promising", "parked", "dropped", "built"] as const;

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(withProfile(`${API_BASE_URL}${path}`), { ...init, headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) } });
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(typeof body.detail === "string" ? body.detail : response.statusText);
  }
  return (await response.json()) as T;
}

export function IdeasBoard({ initial }: { initial: Idea[] }) {
  const [ideas, setIdeas] = useState<Idea[]>(initial);
  const [filter, setFilter] = useState<string>("active");
  const [open, setOpen] = useState<string | null>(null);
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [draftBody, setDraftBody] = useState("");
  const writable = !IS_STATIC;

  const refresh = useCallback(async () => {
    try {
      const response = await fetch(withProfile(BROWSER_IDEAS_URL), { cache: "no-store" });
      if (response.ok) setIdeas(((await response.json()) as { ideas: Idea[] }).ideas);
    } catch {
      // keep what we have; the server-rendered list is still valid
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function patch(id: string, changes: Record<string, unknown>) {
    try {
      await api(`/api/ideas/${id}`, { method: "PATCH", body: JSON.stringify(changes) });
      await refresh();
    } catch (error) {
      setMessage({ kind: "error", text: error instanceof Error ? error.message : "Could not save" });
    }
  }

  async function spark() {
    setBusy(true);
    setMessage({ kind: "ok", text: "Colliding with your local model. A minute or two is normal." });
    try {
      const made = await api<Array<{ title: string }>>("/api/collide", { method: "POST", body: JSON.stringify({ target: target.trim() || null, n: 1 }) });
      setMessage({ kind: "ok", text: made.length ? `New collision: ${made[0]?.title}` : "No unexplored pairs yet. Analyse more papers or relax the thresholds in chimera.toml." });
      await refresh();
    } catch (error) {
      setMessage({ kind: "error", text: error instanceof Error ? error.message : "Collision failed" });
    } finally {
      setBusy(false);
    }
  }

  async function addIdea() {
    if (!draftTitle.trim()) return;
    try {
      await api("/api/ideas", { method: "POST", body: JSON.stringify({ title: draftTitle.trim(), body: draftBody }) });
      setDraftTitle("");
      setDraftBody("");
      await refresh();
    } catch (error) {
      setMessage({ kind: "error", text: error instanceof Error ? error.message : "Could not save" });
    }
  }

  const visible = ideas.filter((idea) => (filter === "all" ? true : filter === "active" ? idea.status !== "dropped" : idea.status === filter));

  return (
    <div className="ideas-board">
      {writable ? (
        <section className="ideas-actions page-shell" aria-label="Create ideas">
          <div className="spark-box">
            <label htmlFor="target" className="mono-label">Aim a collision at a problem (optional)</label>
            <div className="spark-row">
              <input id="target" value={target} onChange={(e) => setTarget(e.target.value)} placeholder="e.g. run a Claude-class model offline on a phone" disabled={busy} />
              <button type="button" className="chimera-button" onClick={spark} disabled={busy}>{busy ? "Colliding…" : target.trim() ? "Collide for this target" : "Spark a collision"}</button>
            </div>
          </div>
          <details className="new-idea">
            <summary className="mono-label">Write your own idea</summary>
            <input value={draftTitle} onChange={(e) => setDraftTitle(e.target.value)} placeholder="Title" />
            <textarea value={draftBody} onChange={(e) => setDraftBody(e.target.value)} placeholder="The idea, in your words" rows={4} />
            <button type="button" className="chimera-button" onClick={addIdea} disabled={!draftTitle.trim()}>Save idea</button>
          </details>
          {message ? <p className={`collide-message ${message.kind}`} role="status">{message.text}</p> : null}
        </section>
      ) : null}

      <nav className="ideas-filter page-shell" aria-label="Filter ideas">
        {["active", ...STATUSES, "all"].map((value) => (
          <button key={value} type="button" className={filter === value ? "active" : ""} onClick={() => setFilter(value)}>{value}</button>
        ))}
        <span className="mono-label">{visible.length} shown</span>
      </nav>

      <section className="idea-grid page-shell">
        {visible.map((idea) => (
          <article key={idea.id} className={`idea-card status-${idea.status}`}>
            <header>
              <span className="mono-label">{idea.kind === "collision" ? "Collision" : idea.kind === "claude" ? "From Claude" : "Yours"}{idea.data?.target ? " · targeted" : ""}</span>
              <h2 className="display-serif text-balance">{idea.title}</h2>
              {idea.data?.pitch ? <p className="idea-pitch text-pretty">{idea.data.pitch}</p> : null}
            </header>

            {idea.papers.length > 0 ? (
              <ul className="idea-sources" aria-label="Built from">
                {idea.papers.map((paper) => <li key={paper.id}><Link href={paperHref(paper)}>{paper.title}</Link></li>)}
              </ul>
            ) : null}

            <button type="button" className="idea-toggle" aria-expanded={open === idea.id} onClick={() => setOpen(open === idea.id ? null : idea.id)}>
              {open === idea.id ? "Hide details" : "Show details"}
            </button>
            {open === idea.id ? <MiniMarkdown text={idea.body} className="idea-body" /> : null}

            <footer>
              <label>
                <span className="mono-label">Status</span>
                <select value={idea.status} disabled={!writable} onChange={(e) => void patch(idea.id, { status: e.target.value })}>
                  {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
              <div className="rating" role="group" aria-label="Rating">
                {[1, 2, 3, 4, 5].map((n) => (
                  <button key={n} type="button" disabled={!writable} aria-pressed={(idea.rating ?? 0) >= n} className={(idea.rating ?? 0) >= n ? "on" : ""}
                    onClick={() => void patch(idea.id, { rating: idea.rating === n ? 0 : n })} aria-label={`${n} star${n > 1 ? "s" : ""}`}>★</button>
                ))}
              </div>
              <textarea className="idea-notes" defaultValue={idea.notes} disabled={!writable} rows={2} placeholder="Your notes…"
                onBlur={(e) => { if (e.target.value !== idea.notes) void patch(idea.id, { notes: e.target.value }); }} />
            </footer>
          </article>
        ))}
        {visible.length === 0 ? <p className="muted-note">Nothing here. Spark a collision, or run <code>chimera collide</code>.</p> : null}
      </section>
    </div>
  );
}
