import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowIcon, ExternalIcon } from "../../../components/icons";
import { SiteHeader } from "../../../components/site-header";
import { ScoreBadge } from "../../../components/score-badge";
import { SiteFooter } from "../../../components/site-footer";
import { TopicStrip } from "../../../components/topic-strip";
import { sections, topics } from "../../../lib/topics";
import { formatCompactNumber, formatMonthYear, getHomepageData, getPaperCatalog } from "../../../lib/papers";
import { paperHref } from "../../../lib/paper-url";
import { getSection, getSectionPapers, getTopic, getTopicPapers } from "../../../lib/topics";

type TopicPageProps = {
  params: Promise<{ topic: string }>;
  searchParams: Promise<{ sort?: string; page?: string }>;
};

const PAGE_SIZE = 50;

type ResolvedCollection = {
  kind: "topic" | "section";
  slug: string;
  label: string;
  shortLabel: string;
  description: string;
  accent: string;
  artwork: string;
  children: Array<{ slug: string; label: string }>;
};

/**
 * A slug is either one of the precise editorial topics or one of the sections
 * that group them. Serving both keeps the original `/topics/reasoning` URLs
 * working now that the vocabulary is finer-grained.
 */
function resolveCollection(slug: string): ResolvedCollection | undefined {
  const topic = getTopic(slug);
  if (topic) {
    return { kind: "topic", slug, label: topic.label, shortLabel: topic.shortLabel, description: topic.description, accent: topic.accent, artwork: topic.artwork, children: [] };
  }
  const section = getSection(slug);
  if (section) {
    return {
      kind: "section",
      slug,
      label: section.label,
      shortLabel: section.label,
      description: `Every collection across ${section.label.toLowerCase()}.`,
      accent: section.accent,
      artwork: section.artwork,
      children: section.topics.map((child) => ({ slug: child.slug, label: child.label })),
    };
  }
  return undefined;
}

export function generateStaticParams() {
  return [...sections.map((s) => ({ topic: s.slug })), ...topics.map((t) => ({ topic: t.slug }))];
}

export async function generateMetadata({ params }: TopicPageProps): Promise<Metadata> {
  const { topic: slug } = await params;
  const topic = resolveCollection(slug);
  return topic ? { title: topic.label, description: topic.description } : {};
}

export default async function TopicPage({ params, searchParams }: TopicPageProps) {
  // A static export has no query string, so sorting/paging falls back to the default view there.
  const isStatic = process.env.NEXT_PUBLIC_CHIMERA_STATIC === "1";
  const [{ topic: slug }, { sort, page: pageParam }] = await Promise.all([params, isStatic ? Promise.resolve({} as { sort?: string; page?: string }) : searchParams]);
  const topic = resolveCollection(slug);
  if (!topic) notFound();

  const [{ papers }, { stats }] = await Promise.all([getPaperCatalog(), getHomepageData()]);
  const topicPapers = topic.kind === "section"
    ? getSectionPapers(topic.slug, papers)
    : getTopicPapers({ slug: topic.slug }, papers);
  const sorted = [...topicPapers].sort((a, b) => {
    if (sort === "score") return (b.score ?? 0) - (a.score ?? 0);
    if (sort === "upvoted") return (b.upvotes ?? 0) - (a.upvotes ?? 0);
    return Date.parse(b.publishedAt) - Date.parse(a.publishedAt);
  });
  const hot = topicPapers.filter((paper) => (paper.score ?? 0) >= stats.threshold).length;
  const repositories = topicPapers.filter((paper) => paper.githubRepository).length;
  const pageCount = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE));
  const page = Number.parseInt(pageParam ?? "1", 10);
  if (!Number.isInteger(page) || page < 1 || page > pageCount) notFound();
  const pageStart = (page - 1) * PAGE_SIZE;
  const displayed = sorted.slice(pageStart, pageStart + PAGE_SIZE);
  const pageEnd = pageStart + displayed.length;
  const childTopics = topic.children.map((child) => ({
    slug: child.slug,
    label: child.label,
    count: getTopicPapers(child, papers).length,
  }));

  return (
    <main>
      <SiteHeader />
      <section className={`topic-detail-hero topic-${topic.accent} page-shell`}>
        <div className="paper-breadcrumb topic-breadcrumb mono-label"><Link href="/">Radar</Link><span>/</span><Link href="/topics">Topics</Link><span>/</span><span>{topic.shortLabel}</span></div>
        <div className="paper-title-block topic-page-title">
          <p className="mono-label">{topic.kind === "section" ? "Topic area" : "Research collection"}</p>
          <h1 className="display-serif text-balance">{topic.label}</h1>
          <p>{topic.description}</p>
        </div>
        <div className="paper-page-art topic-page-art" aria-hidden="true">
          <div className="topic-art-frame">
            <Image src={topic.artwork} alt="" fill priority unoptimized sizes="(max-width: 720px) 100vw, 30vw" />
          </div>
        </div>
        {topic.children.length > 0 ? (
          <nav className="topic-section-children" aria-label={`${topic.label} collections`}>
            <TopicStrip topics={childTopics} />
          </nav>
        ) : null}
        <dl className="paper-stat-row topic-stat-row">
          <div><dt>Papers</dt><dd>{topicPapers.length}</dd></div>
          <div><dt>Breakthrough candidates</dt><dd>{hot}</dd></div>
          <div><dt>With code</dt><dd>{repositories}</dd></div>
        </dl>
      </section>

      <section className="topic-results page-shell">
        <div className="topic-results-bar">
          <p><strong>{pageStart + 1}–{pageEnd}</strong> of {topicPapers.length} papers in this {topic.kind === "section" ? "topic area" : "collection"}</p>
          <nav aria-label="Sort papers">
            <Link className={!sort || sort === "newest" ? "active" : ""} href={`/topics/${slug}`}>Newest</Link>
            <Link className={sort === "score" ? "active" : ""} href={`/topics/${slug}?sort=score`}>Top score</Link>
            <Link className={sort === "upvoted" ? "active" : ""} href={`/topics/${slug}?sort=upvoted`}>Most upvoted</Link>
          </nav>
        </div>
        <div className="topic-paper-list">
          {displayed.map((paper, index) => (
            <article key={paper.id} className="topic-paper-row">
              <span className="topic-paper-rank">{String(pageStart + index + 1).padStart(2, "0")}</span>
              <div className="topic-paper-main">
                <p className="mono-label"><ScoreBadge score={paper.score} threshold={stats.threshold} /> {paper.lab ?? "Independent research"}</p>
                <h2 className="display-serif"><Link href={paperHref(paper)}>{paper.title}</Link></h2>
                <p>{paper.summary}</p>
                <span>{paper.authors.slice(0, 4).join(", ")}{paper.authors.length > 4 ? ", et al." : ""}</span>
              </div>
              <dl className="topic-paper-facts">
                <div><dt>Published</dt><dd>{formatMonthYear(paper.publishedAt)}</dd></div>
                <div><dt>Upvotes</dt><dd>{formatCompactNumber(paper.upvotes)}</dd></div>
                <div><dt>Code</dt><dd>{paper.githubStars != null ? `${formatCompactNumber(paper.githubStars)} stars` : "Not linked"}</dd></div>
              </dl>
              <div className="topic-paper-links">
                <Link href={paperHref(paper)}>Read summary <ArrowIcon /></Link>
                <a href={paper.landingUrl} target="_blank" rel="noreferrer">Original <ExternalIcon /></a>
              </div>
            </article>
          ))}
        </div>
        {pageCount > 1 ? (
          <nav className="collection-pagination" aria-label={`${topic.label} result pages`}>
            {page > 1 ? <Link href={topicPageHref(slug, sort, page - 1)}>← Previous</Link> : <span aria-disabled="true">← Previous</span>}
            <strong>Page {page} of {pageCount}</strong>
            {page < pageCount ? <Link href={topicPageHref(slug, sort, page + 1)}>Next →</Link> : <span aria-disabled="true">Next →</span>}
          </nav>
        ) : null}
      </section>
      <SiteFooter />
    </main>
  );
}

function topicPageHref(slug: string, sort: string | undefined, page: number) {
  const params = new URLSearchParams();
  if (sort && sort !== "newest") params.set("sort", sort);
  if (page > 1) params.set("page", String(page));
  const query = params.toString();
  return `/topics/${slug}${query ? `?${query}` : ""}`;
}
