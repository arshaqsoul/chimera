import type { Metadata } from "next";
import { Suspense } from "react";
import { PaperViewer } from "../../components/paper-viewer";
import { SiteFooter } from "../../components/site-footer";
import { SiteHeader } from "../../components/site-header";
import { getHomepageData } from "../../lib/papers";

export const metadata: Metadata = { title: "Paper" };

/** One page for every paper in the hosted snapshot. The local app uses /papers/[id]. */
export default async function PaperByIdPage() {
  const { stats } = await getHomepageData();
  return (
    <main>
      <SiteHeader />
      <Suspense fallback={<p className="lineage-note page-shell">Loading…</p>}>
        <PaperViewer threshold={stats.threshold} />
      </Suspense>
      <SiteFooter />
    </main>
  );
}
