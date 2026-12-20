import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { SiteHeader } from "../../components/site-header";
import { SiteFooter } from "../../components/site-footer";
import { getPaperCatalog } from "../../lib/papers";
import { getSectionPapers, sections } from "../../lib/topics";

export const metadata: Metadata = { title: "Topics" };

export default async function TopicsPage() {
  const { papers } = await getPaperCatalog();
  // A profile only shows the areas it actually has papers in (a search profile has no "agents" shelf, and vice versa).
  const shown = papers.length ? sections.filter((section) => getSectionPapers(section.slug, papers).length > 0) : sections;

  return (
    <main>
      <SiteHeader />
      <section className="topics-hero page-shell">
        <div>
          <p className="mono-label">Taxonomy</p>
          <h1 className="display-serif text-balance">Browse by area.</h1>
          <p>{shown.reduce((count, section) => count + section.topics.length, 0)} collections across {shown.length} topic areas, covering {papers.filter((p) => p.analyzed).length.toLocaleString("en")} analysed papers.</p>
        </div>
      </section>

      <section className="topic-index-grid page-shell" aria-label="Research topics">
        {shown.map((section, index) => {
          const sectionPapers = getSectionPapers(section.slug, papers);
          const breakthroughs = sectionPapers.filter((paper) => (paper.score ?? 0) >= 7).length;
          const repositories = sectionPapers.filter((paper) => paper.githubRepository).length;
          return (
            <Link
              key={section.slug}
              href={`/topics/${section.slug}`}
              className={`topic-index-card topic-${section.accent} focus-ring`}
              aria-label={`Explore ${section.label}: ${sectionPapers.length} papers`}
            >
              <div className="topic-card-number">{String(index + 1).padStart(2, "0")}</div>
              <div className="topic-index-copy">
                <p className="mono-label">Topic area</p>
                <h2 className="display-serif">{section.label}</h2>
                <p className="topic-index-collection-count">
                  {section.topics.length} {section.topics.length === 1 ? "collection" : "collections"}
                </p>
              </div>
              <div className="topic-index-art" aria-hidden="true">
                <Image src={section.artwork} alt="" fill unoptimized sizes="(max-width: 900px) 90vw, 45vw" />
              </div>
              <dl>
                <div><dt>Papers</dt><dd>{sectionPapers.length}</dd></div>
                <div><dt>Hot</dt><dd>{breakthroughs}</dd></div>
                <div><dt>Code</dt><dd>{repositories}</dd></div>
              </dl>
              <span>Explore topic <span aria-hidden="true">→</span></span>
            </Link>
          );
        })}
      </section>
      <SiteFooter />
    </main>
  );
}
