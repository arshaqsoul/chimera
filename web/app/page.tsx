import Link from "next/link";
import { ArrowIcon } from "../components/icons";
import { FeaturedCarousel } from "../components/featured-carousel";
import { PersonalPaperPick } from "../components/personal-paper-pick";
import { ScoreBadge } from "../components/score-badge";
import { SiteFooter } from "../components/site-footer";
import { SiteHeader } from "../components/site-header";
import { TopicStrip } from "../components/topic-strip";
import { formatMonthYear, getHomepageData, getIdeas } from "../lib/papers";
import { paperHref } from "../lib/paper-url";
import { sections } from "../lib/topics";

export default async function HomePage() {
  const [home, ideas] = await Promise.all([getHomepageData(), getIdeas()]);
  const { stats, breakthroughs, trending, newest, sectionCounts, latestDigest } = home;
  const featured = breakthroughs.length > 0 ? breakthroughs : newest;
  const areas = sections
    .filter((section) => section.slug !== "other")
    .filter((section) => stats.analyzed === 0 || (sectionCounts[section.slug] ?? 0) > 0)
    .map((section) => ({ slug: section.slug, label: section.label, count: sectionCounts[section.slug] ?? 0 }));
  const empty = stats.analyzed === 0;

  return (
    <main>
      <SiteHeader />

      <section className="hero page-shell" aria-labelledby="hero-title">
        <div className="hero-copy">
          <h1 id="hero-title" className="display-serif text-balance">
            <span>The research</span>{" "}
            <span>radar</span>
          </h1>
          <p>{home.profile?.description || "Local models, post-transformer architectures, agents, and ideas from other sciences."} Updated by your own machine.</p>
          {home.profile ? <p className="mono-label">Profile: {home.profile.name}</p> : null}
        </div>
        <dl className="radar-stats" aria-label="Knowledge base size">
          <div><dt>Papers read</dt><dd className="tabular-nums">{stats.analyzed.toLocaleString("en")}</dd></div>
          <div><dt>Indexed</dt><dd className="tabular-nums">{stats.papers.toLocaleString("en")}</dd></div>
          <div><dt>Breakthrough candidates</dt><dd className="tabular-nums">{stats.breakthroughs}</dd></div>
          <div><dt>Ideas</dt><dd className="tabular-nums">{stats.ideas}</dd></div>
        </dl>
      </section>

      {latestDigest ? (
        <section className="digest-strip page-shell" aria-label="Latest digest">
          <p className="mono-label">Latest {latestDigest.kind} digest · {latestDigest.day}</p>
          <Link href={`/digests/${latestDigest.day}-${latestDigest.kind}`} className="focus-ring display-serif text-balance">
            {latestDigest.headline ?? "Open the digest"} <ArrowIcon />
          </Link>
        </section>
      ) : null}

      {empty ? (
        <section className="page-shell offline">
          <p className="mono-label">Nothing here yet</p>
          <h2 className="display-serif">Run the pipeline once.</h2>
          <p>In the project folder: <code>chimera init</code> then <code>chimera run</code>. The first run reads a few days of papers, so it takes a while on a local model.</p>
        </section>
      ) : (
        <>
          <section className="atlas-grid page-shell rule-top" id="collections">
            <aside className="topic-column">
              <h2 className="mono-label">Browse by area</h2>
              <TopicStrip topics={areas} />
              <Link className="signal-link row-link section-action focus-ring" href="/topics">
                All topics <ArrowIcon />
              </Link>
            </aside>

            <section className="featured-story">
              <div className="story-copy">
                <p className="mono-label"><span>01</span> Breakthrough watch</p>
                <h2 className="display-serif text-balance">What might actually change how we build</h2>
                <p className="story-description text-pretty">
                  Ranked by novelty, impact on local and agentic systems, and strength of evidence, with a sceptical second read for the top candidates.
                </p>
                <Link className="signal-link row-link section-action focus-ring" href="/breakthroughs">
                  See the full ranking <ArrowIcon />
                </Link>
              </div>
              <FeaturedCarousel papers={featured} />
            </section>

            <aside className="popular-column">
              <div className="column-heading">
                <h2 className="mono-label">Community buzz</h2>
                <span className="mono-label">Upvotes</span>
              </div>
              {trending.length === 0 ? <p className="muted-note">No Hugging Face upvotes seen yet.</p> : (
                <ol>
                  {trending.slice(0, 4).map((paper, index) => (
                    <li key={paper.id}>
                      <span className="topic-index">{String(index + 1).padStart(2, "0")}</span>
                      <Link href={paperHref(paper)} className="focus-ring">
                        <strong>{paper.title}</strong>
                        <small>{formatMonthYear(paper.publishedAt)}</small>
                      </Link>
                      <span className="upvote tabular-nums">{paper.upvotes}</span>
                    </li>
                  ))}
                </ol>
              )}
              <Link className="signal-link row-link focus-ring" href="/trending">
                See trending <ArrowIcon />
              </Link>
            </aside>
          </section>

          <section className="page-shell rule-top new-papers" aria-labelledby="new-title">
            <div className="related-papers-heading">
              <p className="mono-label">Just analysed</p>
              <h2 id="new-title" className="display-serif text-balance">New in your knowledge base</h2>
            </div>
            <div className="related-paper-grid">
              {newest.slice(0, 6).map((paper, index) => (
                <article key={paper.id} className="related-paper-card">
                  <div className="related-paper-meta">
                    <span className="mono-label">{String(index + 1).padStart(2, "0")}</span>
                    <ScoreBadge score={paper.score} threshold={stats.threshold} />
                  </div>
                  <h3 className="display-serif text-balance"><Link href={paperHref(paper)}>{paper.title}</Link></h3>
                  <p className="text-pretty">{paper.summary}</p>
                  {paper.why ? <p className="why-line text-pretty"><b>Why:</b> {paper.why}</p> : null}
                  <div className="related-paper-footer">
                    <time dateTime={paper.publishedAt}>{formatMonthYear(paper.publishedAt)}</time>
                    <Link href={paperHref(paper)}>Read summary <ArrowIcon /></Link>
                  </div>
                </article>
              ))}
            </div>
          </section>

          <section className="page-shell rule-top collider-teaser" aria-labelledby="collider-title">
            <div>
              <p className="mono-label">The collider</p>
              <h2 id="collider-title" className="display-serif text-balance">Where two papers meet a third problem.</h2>
              <p className="text-pretty">Mechanism from one field, bottleneck from another. Chimera pairs them, drafts a hybrid, and you decide what is worth building.</p>
              <Link className="signal-link row-link section-action focus-ring" href="/ideas">Open the collider <ArrowIcon /></Link>
            </div>
            <ol>
              {ideas.slice(0, 4).map((idea) => (
                <li key={idea.id}><Link href="/ideas" className="focus-ring">{idea.title}</Link><small>{idea.status}</small></li>
              ))}
              {ideas.length === 0 ? <li><small>No ideas yet. Run <code>chimera collide</code>.</small></li> : null}
            </ol>
          </section>

          <PersonalPaperPick papers={[...breakthroughs, ...newest]} />
        </>
      )}
      <SiteFooter />
    </main>
  );
}
