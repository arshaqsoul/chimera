import type { Metadata } from "next";
import Link from "next/link";
import { ArrowIcon } from "../../components/icons";
import { PaperCard } from "../../components/paper-card";
import { ScoreBadge } from "../../components/score-badge";
import { SiteFooter } from "../../components/site-footer";
import { SiteHeader } from "../../components/site-header";
import { formatMonthYear, getHomepageData, getPaperCatalog } from "../../lib/papers";
import { paperHref } from "../../lib/paper-url";
import { getPaperEditorialTopics } from "../../lib/topics";

export const metadata: Metadata = { title: "Breakthrough ranking" };

export default async function BreakthroughsPage() {
  const [{ papers }, { stats }] = await Promise.all([getPaperCatalog(), getHomepageData()]);
  const ranked = papers.filter((p) => p.analyzed && p.score !== null && p.score !== undefined).sort((a, b) => (b.score ?? 0) - (a.score ?? 0)).slice(0, 60);
  const candidates = ranked.filter((p) => (p.score ?? 0) >= stats.threshold).length;

  return (
    <main>
      <SiteHeader />
      <section className="ranking-hero page-shell">
        <div>
          <p className="mono-label">Ranking / by breakthrough score</p>
          <h1 className="display-serif text-balance">The papers worth a second look.</h1>
          <p className="text-pretty">Score = novelty, impact on local and agentic systems, and evidence, scored harshly by a local model, with a sceptical reread for the top candidates. Treat it as a filter, not a verdict.</p>
        </div>
        <dl className="ranking-hero-stats">
          <div><dt>Candidates ≥ {stats.threshold}</dt><dd className="tabular-nums">{candidates}</dd></div>
          <div><dt>Ranked</dt><dd className="tabular-nums">{ranked.length}</dd></div>
          <div><dt>Method</dt><dd>LLM + sceptic</dd></div>
        </dl>
      </section>

      <section className="trending-ranking page-shell" aria-label="Papers by breakthrough score">
        {ranked.map((paper, index) => (
          <article key={paper.id} className="trending-ranking-card">
            <div className="trending-cover-wrap">
              <span className="trending-rank tabular-nums">{String(index + 1).padStart(2, "0")}</span>
              <PaperCard paper={paper} accent={index % 3 === 0 ? "magenta" : index % 3 === 1 ? "yellow" : "cyan"} />
            </div>
            <div className="trending-ranking-copy">
              <p className="mono-label">
                <ScoreBadge score={paper.score} threshold={stats.threshold} />{" "}
                {getPaperEditorialTopics(paper).map((t) => t.label).join(" · ") || "Uncategorised"}
              </p>
              <h2 className="display-serif text-balance"><Link href={paperHref(paper)}>{paper.title}</Link></h2>
              <p className="text-pretty">{paper.summary}</p>
              {paper.why ? <p className="why-line text-pretty"><b>Why it might matter:</b> {paper.why}</p> : null}
              <dl>
                <div><dt>Published</dt><dd>{formatMonthYear(paper.publishedAt)}</dd></div>
                <div><dt>Upvotes</dt><dd className="tabular-nums">{paper.upvotes ?? "n/a"}</dd></div>
                <div><dt>Code</dt><dd className="tabular-nums">{paper.githubStars != null ? `${paper.githubStars} stars` : "Not linked"}</dd></div>
              </dl>
              <Link className="signal-link ranking-card-link focus-ring" href={paperHref(paper)}>Read summary <ArrowIcon /></Link>
            </div>
          </article>
        ))}
        {ranked.length === 0 ? <p className="muted-note">No analysed papers yet.</p> : null}
      </section>
      <SiteFooter />
    </main>
  );
}
