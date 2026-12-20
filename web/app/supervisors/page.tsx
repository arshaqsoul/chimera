import type { Metadata } from "next";
import { PitchButton } from "../../components/pitch-button";
import { SiteFooter } from "../../components/site-footer";
import { SiteHeader } from "../../components/site-header";
import { getSupervisors } from "../../lib/papers";

export const metadata: Metadata = { title: "PhD supervisor scout" };

export default async function SupervisorsPage() {
  const { supervisors, pitches, program } = await getSupervisors();
  const ranked = supervisors.filter((s) => s.have_works > 0);
  return (
    <main>
      <SiteHeader />
      <section className="ranking-hero page-shell">
        <div>
          <p className="mono-label">PhD / supervisors / pitch angles</p>
          <h1 className="display-serif text-balance">Supervisor scout.</h1>
          <p className="text-pretty">{program ?? "Your target programme"}. Supervisors ranked by how much their recent publications overlap with your interests and with what you have been reading. Public metadata from OpenAlex; nothing here contacts anyone.</p>
        </div>
        <dl className="ranking-hero-stats">
          <div><dt>Supervisors</dt><dd className="tabular-nums">{supervisors.length}</dd></div>
          <div><dt>With data</dt><dd className="tabular-nums">{ranked.length}</dd></div>
          <div><dt>Pitch angles</dt><dd className="tabular-nums">{pitches.length}</dd></div>
        </dl>
      </section>
      {ranked.length === 0 ? (
        <section className="page-shell offline">
          <h2 className="display-serif">No supervisor data yet.</h2>
          <p>Run <code>chimera scout sync</code> once, then refresh. It reads each supervisor&apos;s recent publications from OpenAlex.</p>
        </section>
      ) : (
        <section className="idea-grid page-shell">
          {ranked.map((s, index) => {
            const mine = pitches.filter((p) => p.supervisor_id === s.id);
            return (
              <article key={s.id} className="idea-card">
                <header>
                  <span className="mono-label">#{index + 1} · score {s.score.toFixed(2)} · interests {s.interest_fit.toFixed(2)} · your reading {s.reading_overlap.toFixed(2)}</span>
                  <h2 className="display-serif">{s.name}</h2>
                  <p className="idea-pitch">{s.areas}</p>
                  {s.domains.length ? <ul className="concept-list">{s.domains.map((d) => <li key={d}>{d}</li>)}</ul> : null}
                </header>
                <div>
                  <p className="mono-label">Recent work</p>
                  <ul className="idea-sources">
                    {s.recent_works.slice(0, 4).map((w) => (
                      <li key={w.id}>{w.url ? <a href={w.url} target="_blank" rel="noreferrer">{w.title}</a> : w.title}<small>{w.year}</small></li>
                    ))}
                  </ul>
                </div>
                {s.bridges.length ? (
                  <div>
                    <p className="mono-label">Where your reading meets theirs</p>
                    <ul className="idea-sources">
                      {s.bridges.slice(0, 2).map((b) => (
                        <li key={b.paper_id}>You read: {b.paper_title}<small>↔ their “{b.work_title}” ({b.similarity.toFixed(2)})</small></li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {mine.map((p) => (
                  <details key={p.id} className="idea-body">
                    <summary>{p.title}</summary>
                    <p><strong>Problem.</strong> {p.data.problem}</p>
                    <p><strong>Approach.</strong> {p.data.approach}</p>
                    <p><strong>Why this supervisor.</strong> {p.data.why_this_supervisor}</p>
                    <p><strong>First year.</strong> {p.data.first_year_plan}</p>
                    <p><strong>Risks.</strong> {p.data.risks}</p>
                  </details>
                ))}
                <footer><PitchButton name={s.name} /></footer>
              </article>
            );
          })}
        </section>
      )}
      <SiteFooter note="Pitch angles are drafts. Read the actual papers before you write to anyone." />
    </main>
  );
}
