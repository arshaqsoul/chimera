import type { Metadata } from "next";
import { LineageGraph } from "../../components/lineage-graph";
import { SiteFooter } from "../../components/site-footer";
import { SiteHeader } from "../../components/site-header";

export const metadata: Metadata = { title: "Lineage" };

export default function LineagePage() {
  return (
    <main>
      <SiteHeader />
      <section className="ranking-hero page-shell">
        <div>
          <p className="mono-label">Papers / concepts / what built on what</p>
          <h1 className="display-serif text-balance">Lineage.</h1>
          <p className="text-pretty">Time runs left to right. An arrow means the later paper built on the earlier one. Click an arrow for the sentence behind it, or a paper for its concept.</p>
        </div>
      </section>
      <LineageGraph />
      <SiteFooter />
    </main>
  );
}
