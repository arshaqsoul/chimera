"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { API_BASE_URL, IS_STATIC } from "../lib/public-storage";
import { setProfileCookie } from "./profile-switcher";

const CATEGORY_PRESETS = [
  ["cs.AI", "Artificial intelligence"], ["cs.LG", "Machine learning"], ["cs.CL", "Language"], ["cs.IR", "Information retrieval"],
  ["cs.DB", "Databases"], ["cs.DS", "Data structures"], ["cs.DC", "Distributed computing"], ["cs.SE", "Software engineering"],
  ["cs.MA", "Multi-agent"], ["cs.CV", "Vision"], ["cs.HC", "Human-computer interaction"], ["cs.CR", "Security"],
  ["cs.AR", "Hardware"], ["cs.NE", "Neural and evolutionary"], ["stat.ML", "Stats ML"], ["q-bio.NC", "Neuroscience"],
] as const;

type Template = { id: string; name: string; description: string };

const lines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);
const csv = (text: string) => text.split(/[,\n]/).map((l) => l.trim()).filter(Boolean);

function Form() {
  const router = useRouter();
  const edit = useSearchParams().get("edit");
  const [templates, setTemplates] = useState<Template[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({
    name: "", template: "", description: "", goal: "", interests: "", avoid: "", categories: ["cs.AI", "cs.LG"] as string[],
    wildcardCategories: "", terms: "", boost: "", useHf: true, wildcards: 0, deep: 20,
  });
  const set = <K extends keyof typeof f>(k: K, v: (typeof f)[K]) => setF((p) => ({ ...p, [k]: v }));

  useEffect(() => {
    if (IS_STATIC) return;
    fetch(`${API_BASE_URL}/api/profiles`).then((r) => r.json()).then((d: { templates: Template[] }) => setTemplates(d.templates)).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!edit) return;
    fetch(`${API_BASE_URL}/api/profiles/${encodeURIComponent(edit)}`).then((r) => r.json()).then((p) => {
      setF({
        name: p.name, template: "", description: p.description, goal: p.goal, interests: p.interests.join("\n"), avoid: p.avoid.join("\n"),
        categories: p.categories, wildcardCategories: p.wildcard_categories.join(", "), terms: (p.terms ?? []).join(", "),
        boost: p.boost_terms.join(", "), useHf: p.use_hf, wildcards: p.wildcards_per_run, deep: p.deep_per_run,
      });
    }).catch(() => setError("Could not load that profile"));
  }, [edit]);

  if (IS_STATIC) return <p>Profiles are created in the local dashboard, not the hosted snapshot.</p>;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = {
      name: f.name, template: f.template || null, description: f.description, goal: f.goal, interests: lines(f.interests), avoid: lines(f.avoid),
      categories: f.categories, wildcard_categories: csv(f.wildcardCategories), terms: csv(f.terms), boost_terms: csv(f.boost),
      use_hf: f.useHf, wildcards_per_run: f.wildcards, deep_per_run: f.deep, activate: false, ...(edit ? { slug: edit, overwrite: true } : {}),
    };
    try {
      const r = await fetch(`${API_BASE_URL}/api/profiles`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const data = await r.json();
      if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail));
      setProfileCookie(data.slug);
      router.push("/profiles");
      router.refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save the profile");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="profile-form" onSubmit={submit}>
      {!edit && templates.length ? (
        <fieldset>
          <legend>Start from</legend>
          <div className="template-row">
            <button type="button" className={`chip-button${f.template === "" ? " on" : ""}`} onClick={() => set("template", "")}>Blank</button>
            {templates.map((t) => (
              <button type="button" key={t.id} title={t.description} className={`chip-button${f.template === t.id ? " on" : ""}`} onClick={() => set("template", t.id)}>{t.name}</button>
            ))}
          </div>
          {f.template ? <p className="hint">The template fills anything you leave empty below; whatever you type overrides it.</p> : null}
        </fieldset>
      ) : null}
      <label>Name<input required value={f.name} onChange={(e) => set("name", e.target.value)} placeholder="Search and retrieval" disabled={!!edit} /></label>
      <label>One-line description<input value={f.description} onChange={(e) => set("description", e.target.value)} placeholder="What this profile is for" /></label>
      <label>Goal: what counts as a great paper for this profile?
        <textarea rows={5} value={f.goal} onChange={(e) => set("goal", e.target.value)} placeholder="Be specific. The local model reads this when it scores every paper. Include problem-finding or standards work if you want it." />
      </label>
      <label>Interests (one per line)
        <textarea required={!f.template} rows={7} value={f.interests} onChange={(e) => set("interests", e.target.value)} placeholder={"BM25 and lexical retrieval\nLearned sparse retrieval such as SPLADE\nHybrid search and rank fusion"} />
      </label>
      <label>Not interested (one per line, pushes these down)
        <textarea rows={3} value={f.avoid} onChange={(e) => set("avoid", e.target.value)} placeholder={"Video and image generation\nRobotics"} />
      </label>
      <fieldset>
        <legend>arXiv categories to watch</legend>
        <div className="template-row">
          {CATEGORY_PRESETS.map(([id, label]) => (
            <button type="button" key={id} title={label} className={`chip-button${f.categories.includes(id) ? " on" : ""}`}
              onClick={() => set("categories", f.categories.includes(id) ? f.categories.filter((c) => c !== id) : [...f.categories, id])}>{id}</button>
          ))}
        </div>
      </fieldset>
      <label>Extra keywords that boost a paper (comma separated)<input value={f.boost} onChange={(e) => set("boost", e.target.value)} placeholder="bm25, splade, rank fusion" /></label>
      <details>
        <summary>Advanced</summary>
        <label>Cross-domain wildcard categories (comma separated; empty = none)<input value={f.wildcardCategories} onChange={(e) => set("wildcardCategories", e.target.value)} placeholder="q-bio.NC, physics.comp-ph" /></label>
        <label>Wildcard keywords<input value={f.terms} onChange={(e) => set("terms", e.target.value)} /></label>
        <label className="inline"><input type="checkbox" checked={f.useHf} onChange={(e) => set("useHf", e.target.checked)} /> Use Hugging Face Daily Papers (popularity signal; mostly ML)</label>
        <label>Wildcard picks per run<input type="number" min={0} max={50} value={f.wildcards} onChange={(e) => set("wildcards", Number(e.target.value))} /></label>
        <label>Papers analysed in depth per run<input type="number" min={1} max={100} value={f.deep} onChange={(e) => set("deep", Number(e.target.value))} /></label>
      </details>
      {error ? <p className="collide-message error" role="alert">{error}</p> : null}
      <div className="profile-actions">
        <button className="chimera-button" type="submit" disabled={busy}>{busy ? "Saving…" : edit ? "Save changes" : "Create profile"}</button>
      </div>
      <p className="hint">After creating, fetch its papers: <code>chimera --profile &lt;id&gt; run</code> (the id is the name in lowercase with dashes).</p>
    </form>
  );
}

export function ProfileForm() {
  return <Suspense fallback={null}><Form /></Suspense>;
}
