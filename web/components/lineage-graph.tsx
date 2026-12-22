"use client";

import { useEffect, useMemo, useState } from "react";
import { COLUMN, LEFT, layout, type LineageData, type LineageEdge } from "../lib/lineage-layout";
import { API_BASE_URL, IS_STATIC, withProfile } from "../lib/public-storage";

type Selection = { kind: "concept"; id: string } | { kind: "edge"; edge: LineageEdge } | null;

const shortTitle = (title: string) => {
  const head = title.split(":")[0]!;
  return head.length > 18 ? `${head.slice(0, 17)}…` : head;
};

export function LineageGraph() {
  const [data, setData] = useState<LineageData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [family, setFamily] = useState("all");
  const [showMentions, setShowMentions] = useState(false);
  const [selected, setSelected] = useState<Selection>(null);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    if (IS_STATIC) return;
    fetch(withProfile(`${API_BASE_URL}/api/lineage`), { cache: "no-store" })
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw new Error(body.detail ?? r.statusText);
        setData(body as LineageData);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  const view = useMemo(() => {
    if (!data) return null;
    const familyOf = new Map(data.concepts.map((c) => [c.id, c.family]));
    const nodes = data.nodes.filter((n) => family === "all" || familyOf.get(n.concept) === family);
    const placed = layout(nodes, data.concepts);
    const edges = data.edges.filter(
      (e) => (showMentions || e.relation !== "mentions") && placed.positions.has(e.src) && placed.positions.has(e.dst),
    );
    return { nodes, edges, familyOf, ...placed };
  }, [data, family, showMentions]);

  if (IS_STATIC) return <p className="lineage-note page-shell">The lineage graph is available in the local app.</p>;
  if (error) return <p className="lineage-note page-shell">Could not load the graph: {error}. Is <code>chimera serve</code> running?</p>;
  if (!data || !view) return <p className="lineage-note page-shell">Loading…</p>;
  if (!data.nodes.length) {
    return <p className="lineage-note page-shell">This profile has no lineage yet. Switch to a lineage profile such as AI basics.</p>;
  }

  const title = new Map(data.nodes.map((n) => [n.id, n]));
  const families = [...new Set(data.concepts.map((c) => c.family))];
  const concept = selected?.kind === "concept" ? data.concepts.find((c) => c.id === selected.id) : undefined;
  const history = concept ? data.nodes.filter((n) => n.concept === concept.id || n.others.includes(concept.id)) : [];
  const newest = history.slice(-3).reverse();
  const inConcept = new Set(history.map((n) => n.id));
  const { checked, wrong } = data.error_rate;

  async function saveIdea() {
    if (!concept) return;
    const body = newest.map((n) => `${n.year} ${n.title}\nStill open: ${n.limitations || "not stated"}`).join("\n\n");
    const r = await fetch(withProfile(`${API_BASE_URL}/api/ideas`), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: `Open problem: ${concept.name}`, body, paper_ids: newest.map((n) => n.id) }),
    });
    setSaved(r.ok ? "Saved to the idea board." : "Could not save.");
  }

  return (
    <section className="lineage page-shell">
      <div className="lineage-controls">
        <label>Family{" "}
          <select value={family} onChange={(e) => setFamily(e.target.value)}>
            <option value="all">all</option>
            {families.map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
        </label>
        <label>Concept{" "}
          <select value={concept?.id ?? ""} onChange={(e) => { setSaved(null); setSelected(e.target.value ? { kind: "concept", id: e.target.value } : null); }}>
            <option value="">choose…</option>
            {data.concepts.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
        <label><input type="checkbox" checked={showMentions} onChange={(e) => setShowMentions(e.target.checked)} /> show mentions</label>
        <span className="mono-label">
          {view.nodes.length} papers · {view.edges.length} arrows · {checked ? `${wrong} of ${checked} sampled arrows were wrong` : "arrows not yet checked"}
        </span>
      </div>
      <div className="lineage-scroll">
        <svg width={view.width} height={view.height} role="img" aria-label="Which paper built on which, oldest on the left">
          <defs>
            <marker id="arrow" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z" /></marker>
          </defs>
          {view.bands.map((b) => (
            <g key={b.family}>
              <line className="lineage-band" x1={0} x2={view.width} y1={b.top} y2={b.top} />
              <text className="lineage-family" x={4} y={b.top + 16}>{b.family}</text>
            </g>
          ))}
          {view.years.map((y, i) => <text key={y} className="lineage-year" x={LEFT + i * COLUMN} y={18}>{y}</text>)}
          {view.edges.map((e) => {
            const a = view.positions.get(e.src)!;
            const b = view.positions.get(e.dst)!;
            const bend = a.x === b.x ? 40 : (b.x - a.x) / 2;
            const d = `M${a.x},${a.y} C${a.x + bend},${a.y} ${a.x === b.x ? b.x + bend : b.x - bend},${b.y} ${b.x},${b.y}`;
            const active = selected?.kind === "edge" && selected.edge === e;
            const dim = concept && !(inConcept.has(e.src) && inConcept.has(e.dst));
            return (
              <g key={`${e.src}>${e.dst}`} className={`lineage-edge ${e.relation}${active ? " active" : ""}${dim ? " dim" : ""}`} onClick={() => setSelected({ kind: "edge", edge: e })}>
                <path className="lineage-line" d={d} markerEnd="url(#arrow)" />
                <path className="lineage-hit" d={d}><title>{`${title.get(e.dst)?.title} ${e.relation.replace("_", " ")} ${title.get(e.src)?.title}`}</title></path>
              </g>
            );
          })}
          {view.nodes.map((n) => {
            const p = view.positions.get(n.id)!;
            return (
              <g key={n.id} className={`lineage-node${concept && !inConcept.has(n.id) ? " dim" : ""}${n.from_abstract ? " thin" : ""}`}
                onClick={() => { setSaved(null); setSelected({ kind: "concept", id: n.concept }); }}>
                <circle cx={p.x} cy={p.y} r={5} />
                <text x={p.x + 8} y={p.y + 4}>{shortTitle(n.title)}</text>
                <title>{`${n.year} ${n.title}${n.from_abstract ? " (full text not read)" : ""}`}</title>
              </g>
            );
          })}
        </svg>
      </div>

      {(data.flagged.backwards.length > 0 || data.flagged.unmatched.length > 0) && (
        <details>
          <summary>{data.flagged.backwards.length} arrows point back in time · {data.flagged.unmatched.length} papers without a concept</summary>
          <ul>
            {data.flagged.backwards.map((b) => <li key={`${b.src}>${b.dst}`}>not drawn: {b.dst} citing the later {b.src}</li>)}
            {data.flagged.unmatched.map((id) => <li key={id}>no concept: {id}</li>)}
          </ul>
        </details>
      )}

      {selected?.kind === "edge" && (
        <aside className="lineage-panel">
          <p className="mono-label">{selected.edge.relation.replace("_", " ")} · {selected.edge.review === "reviewed" ? "reviewed" : "model only"}</p>
          <h2 className="display-serif">{title.get(selected.edge.dst)?.title} ← {title.get(selected.edge.src)?.title}</h2>
          <blockquote>“{selected.edge.quote}”</blockquote>
        </aside>
      )}

      {concept && (
        <aside className="lineage-panel">
          <p className="mono-label">{concept.family}</p>
          <h2 className="display-serif">{concept.name}</h2>
          <p>{concept.definition}</p>
          <h3>How it developed</h3>
          <ol>{history.map((n) => <li key={n.id}>{n.year} · {n.url ? <a href={n.url} target="_blank" rel="noreferrer">{n.title}</a> : n.title}</li>)}</ol>
          <h3>Newest papers and what they leave open</h3>
          {newest.map((n) => <p key={n.id}><strong>{n.title}.</strong> {n.limitations || "No limitations recorded."}</p>)}
          <button type="button" className="focus-ring" onClick={saveIdea} disabled={!newest.length}>Save as idea</button>
          {saved && <span> {saved}</span>}
        </aside>
      )}
    </section>
  );
}
