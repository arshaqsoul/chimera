import type { Metadata } from "next";
import Link from "next/link";
import { notFound, permanentRedirect } from "next/navigation";
import { CollideButton } from "../../../components/collide-button";
import { ArrowIcon, ExternalIcon } from "../../../components/icons";
import { ScoreBadge } from "../../../components/score-badge";
import { SiteFooter } from "../../../components/site-footer";
import { SiteHeader } from "../../../components/site-header";
import { parsePaperSummaryMarkdown } from "../../../lib/paper-summary";
import { formatCompactNumber, formatMonthYear, getHomepageData, getPaperCatalog, getPaperDetails, resolvePaperRoute } from "../../../lib/papers";
import { paperHref } from "../../../lib/paper-url";
import { getPaperEditorialTopics } from "../../../lib/topics";

type PaperPageProps = { params: Promise<{ id: string }> };

export async function generateStaticParams() {
  const { papers } = await getPaperCatalog();
  const params = papers.map((paper) => ({ id: paper.slug ?? paper.id }));
  return params.length ? params : [{ id: "none" }];
}

export async function generateMetadata({ params }: PaperPageProps): Promise<Metadata> {
  const { id } = await params;
  const route = await resolvePaperRoute(id);
  return route ? { title: route.listing.title } : {};
}

const SCORE_LABELS: Record<string, string> = {
  novelty: "Novelty",
  local_impact: "Local / efficient inference",
  architecture_shift: "Architecture shift",
  agentic_leverage: "Agentic leverage",
  cross_domain: "Cross-domain reach",
  goal_fit: "Fit with your goal",
  evidence: "Evidence",
};

export default async function PaperPage({ params }: PaperPageProps) {
  const { id } = await params;
  const route = await resolvePaperRoute(id);
  if (!route) notFound();
  if (id !== route.slug) permanentRedirect(`/papers/${route.slug}`);

  const [details, { stats }] = await Promise.all([getPaperDetails(route.sourceId), getHomepageData()]);
  if (!details) notFound();
  const { paper, relatedPapers, ideas } = details;
  const summary = parsePaperSummaryMarkdown(paper.summary);
  const editorialTopics = getPaperEditorialTopics(paper);
  const analysed = paper.analyzed === true;

  return (
    <main>
      <SiteHeader />
      <article className="paper-page page-shell">
        <header className="paper-page-header no-artwork">
          <div className="paper-breadcrumb mono-label">
            <Link href="/">Radar</Link><span>/</span>
            {editorialTopics[0] ? <Link href={`/topics/${editorialTopics[0].slug}`}>{editorialTopics[0].label}</Link> : <span>Paper</span>}
          </div>
          <div className="paper-title-block">
            <p className="mono-label">arXiv {paper.arxivId ?? paper.id}{paper.isWildcard ? " · cross-domain wildcard" : ""}</p>
            <h1 className="display-serif text-balance">{paper.title}</h1>
            <p className="paper-byline">
              {paper.authors.slice(0, 12).join(", ")}
              {paper.authors.length > 12 ? ", et al." : ""}
            </p>
          </div>
          <dl className="paper-stat-row">
            <div><dt>Breakthrough score</dt><dd><ScoreBadge score={paper.score} threshold={stats.threshold} /></dd></div>
            <div><dt>Published</dt><dd>{formatMonthYear(paper.publishedAt)}</dd></div>
            <div><dt>HF upvotes</dt><dd>{formatCompactNumber(paper.upvotes)}</dd></div>
            <div><dt>GitHub</dt><dd>{paper.githubRepository && paper.githubStars != null ? <a href={paper.githubRepository} target="_blank" rel="noreferrer">{formatCompactNumber(paper.githubStars)} stars <ExternalIcon /></a> : "Not linked"}</dd></div>
          </dl>
        </header>

        <div className="paper-page-grid">
          <aside className="paper-page-aside">
            {editorialTopics.length > 0 ? (
              <div>
                <p className="mono-label">Topics</p>
                <ul>{editorialTopics.map((topic) => <li key={topic.slug}><Link href={`/topics/${topic.slug}`}>{topic.label}</Link></li>)}</ul>
              </div>
            ) : null}
            {analysed && paper.scores ? (
              <div>
                <p className="mono-label">Score breakdown</p>
                <dl className="score-breakdown">
                  {Object.entries(paper.scores).map(([key, value]) => (
                    <div key={key}><dt>{SCORE_LABELS[key] ?? key}</dt><dd className="tabular-nums">{Number(value).toFixed(1)}</dd></div>
                  ))}
                </dl>
              </div>
            ) : null}
            {paper.concepts && paper.concepts.length > 0 ? (
              <div>
                <p className="mono-label">Concepts</p>
                <ul className="concept-list">{paper.concepts.map((c) => <li key={c}>{c}</li>)}</ul>
              </div>
            ) : null}
            <div className="paper-actions">
              <a href={paper.landingUrl} target="_blank" rel="noreferrer">Read on arXiv <ExternalIcon /></a>
              {paper.pdfUrl ? <a href={paper.pdfUrl} target="_blank" rel="noreferrer">PDF <ExternalIcon /></a> : null}
              {paper.githubRepository ? <a href={paper.githubRepository} target="_blank" rel="noreferrer">View code <ExternalIcon /></a> : null}
              {paper.projectPage ? <a href={paper.projectPage} target="_blank" rel="noreferrer">Project page <ExternalIcon /></a> : null}
            </div>
            {analysed ? <CollideButton paperId={paper.id} /> : null}
          </aside>

          <section className="paper-reading-column">
            {!analysed ? (
              <div className="reading-section">
                <p className="mono-label">Indexed only</p>
                <p className="text-pretty">This paper was found and searchable, but did not make the reading shortlist, so it has no deep analysis yet. The abstract is below.</p>
              </div>
            ) : (
              <>
                <div className="reading-section">
                  <p className="mono-label"><span>01</span> In brief</p>
                  <h2 className="display-serif">Summary</h2>
                  <div className="summary-lede">
                    {summary.paragraphs.map((paragraph, index) => <p className="text-pretty" key={`${index}-${paragraph}`}>{paragraph}</p>)}
                    {summary.bullets.length ? <ul>{summary.bullets.map((bullet) => <li key={bullet}>{bullet}</li>)}</ul> : null}
                  </div>
                  {paper.why ? <p className="why-line text-pretty"><b>Why it might matter:</b> {paper.why}</p> : null}
                </div>

                <div className="reading-section">
                  <p className="mono-label"><span>02</span> Collision fuel</p>
                  <h2 className="display-serif">Problem and mechanism</h2>
                  <dl className="bridge-list">
                    <div><dt>The problem it attacks</dt><dd className="text-pretty">{paper.problem}</dd></div>
                    {paper.problem_evidence ? <div><dt>How the problem was shown to be real</dt><dd className="text-pretty">{paper.problem_evidence}</dd></div> : null}
                    <div><dt>The core mechanism</dt><dd className="text-pretty">{paper.mechanism}</dd></div>
                    {paper.limitations ? <div><dt>Where it stops working</dt><dd className="text-pretty">{paper.limitations}</dd></div> : null}
                  </dl>
                </div>

                {paper.critique ? (
                  <div className="reading-section">
                    <p className="mono-label"><span>03</span> Second opinion</p>
                    <h2 className="display-serif">The sceptic&apos;s objection</h2>
                    <p className="text-pretty">{paper.critique}</p>
                  </div>
                ) : null}
              </>
            )}

            <div className="reading-section">
              <p className="mono-label"><span>{analysed ? (paper.critique ? "04" : "03") : "01"}</span> From the paper</p>
              <h2 className="display-serif">Abstract</h2>
              <p className="paper-abstract-full text-pretty">{paper.abstract ?? "No abstract was available."}</p>
            </div>

            {ideas.length > 0 ? (
              <div className="reading-section">
                <p className="mono-label"><span>★</span> Ideas</p>
                <h2 className="display-serif">Used in your collider</h2>
                <ul className="idea-links">{ideas.map((idea) => <li key={idea.id}><Link href="/ideas">{idea.title}</Link> <small>{idea.status}</small></li>)}</ul>
              </div>
            ) : null}
          </section>
        </div>

        {relatedPapers.length ? (
          <section className="related-papers" id="related-papers" aria-labelledby="related-papers-title">
            <div className="related-papers-heading">
              <p className="mono-label">Nearby in your knowledge base</p>
              <h2 id="related-papers-title" className="display-serif text-balance">Related papers</h2>
            </div>
            <div className="related-paper-grid">
              {relatedPapers.map((related, index) => (
                <article key={related.id} className="related-paper-card">
                  <div className="related-paper-meta">
                    <span className="mono-label">{String(index + 1).padStart(2, "0")}</span>
                    <ScoreBadge score={related.score} threshold={stats.threshold} />
                  </div>
                  <h3 className="display-serif text-balance"><Link href={paperHref(related)}>{related.title}</Link></h3>
                  <p className="text-pretty">{related.summary}</p>
                  <div className="related-paper-footer">
                    <time dateTime={related.publishedAt}>{formatMonthYear(related.publishedAt)}</time>
                    <Link href={paperHref(related)}>Read summary <ArrowIcon /></Link>
                  </div>
                </article>
              ))}
            </div>
          </section>
        ) : null}
      </article>
      <SiteFooter />
    </main>
  );
}
