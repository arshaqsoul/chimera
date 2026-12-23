import type { Metadata } from "next";
import { notFound, permanentRedirect } from "next/navigation";
import { PaperArticle } from "../../../components/paper-article";
import { SiteFooter } from "../../../components/site-footer";
import { SiteHeader } from "../../../components/site-header";
import { getHomepageData, getPaperCatalog, getPaperDetails, resolvePaperRoute } from "../../../lib/papers";
import { IS_STATIC } from "../../../lib/public-storage";

type PaperPageProps = { params: Promise<{ id: string }> };

export async function generateStaticParams() {
  // The hosted snapshot has no page per paper (Cloudflare limits files): /paper/?id= serves them all.
  if (IS_STATIC) return [{ id: "none" }];
  const { papers } = await getPaperCatalog();
  const params = papers.map((paper) => ({ id: paper.slug ?? paper.id }));
  return params.length ? params : [{ id: "none" }];
}

export async function generateMetadata({ params }: PaperPageProps): Promise<Metadata> {
  const { id } = await params;
  const route = await resolvePaperRoute(id);
  return route ? { title: route.listing.title } : {};
}

export default async function PaperPage({ params }: PaperPageProps) {
  const { id } = await params;
  const route = await resolvePaperRoute(id);
  if (!route) notFound();
  if (id !== route.slug) permanentRedirect(`/papers/${route.slug}`);

  const [details, { stats }] = await Promise.all([getPaperDetails(route.sourceId), getHomepageData()]);
  if (!details) notFound();
  return (
    <main>
      <SiteHeader />
      <PaperArticle details={details} threshold={stats.threshold} />
      <SiteFooter />
    </main>
  );
}
