import type { Metadata } from "next";
import Link from "next/link";
import { ArrowIcon } from "../../components/icons";
import { PaperCard } from "../../components/paper-card";
import { ScoreBadge } from "../../components/score-badge";
import { SiteFooter } from "../../components/site-footer";
import { SiteHeader } from "../../components/site-header";
import { formatMonthYear, getHomepageData } from "../../lib/papers";
import { paperHref } from "../../lib/paper-url";

export const metadata: Metadata = { title: "Community trending" };

export default async function TrendingPage() {
  const { trending, stats } = await getHomepageData();
  return (
    <main>
      <SiteHeader />
      <section className="ranking-hero page-shell">
        <div>
          <p className="mono-label">Hugging Face Daily Papers / last 14 days</p>
          <h1 className="display-serif text-balance">What the community is upvoting.</h1>
          <p className="text-pretty">Popularity is a signal, not a quality score. Compare it with the breakthrough ranking: where they disagree is often interesting.</p>
        </div>
      </section>
      <section className="trending-ranking page-shell" aria-label="Community trending papers">
        {trending.map((paper, index) => (
          <article key={paper.id} className="trending-ranking-card">
            <div className="trending-cover-wrap">
              <span className="trending-rank tabular-nums">{String(index + 1).padStart(2, "0")}</span>
              <PaperCard paper={paper} accent={index % 3 === 0 ? "magenta" : index % 3 === 1 ? "yellow" : "cyan"} />
            </div>
            <div className="trending-ranking-copy">
              <p className="mono-label"><ScoreBadge score={paper.score} threshold={stats.threshold} /> {paper.lab ?? "Independent research"}</p>
              <h2 className="display-serif text-balance"><Link href={paperHref(paper)}>{paper.title}</Link></h2>
              <p className="text-pretty">{paper.summary}</p>
              <dl>
                <div><dt>Published</dt><dd>{formatMonthYear(paper.publishedAt)}</dd></div>
                <div><dt>Upvotes</dt><dd className="tabular-nums">{paper.upvotes ?? "n/a"}</dd></div>
                <div><dt>Code</dt><dd className="tabular-nums">{paper.githubStars != null ? `${paper.githubStars} stars` : "Not linked"}</dd></div>
              </dl>
              <Link className="signal-link ranking-card-link focus-ring" href={paperHref(paper)}>Read summary <ArrowIcon /></Link>
            </div>
          </article>
        ))}
        {trending.length === 0 ? <p className="muted-note">No Hugging Face upvote data yet.</p> : null}
      </section>
      <SiteFooter />
    </main>
  );
}
