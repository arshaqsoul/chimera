import type { Metadata } from "next";
import Link from "next/link";
import { ArrowIcon } from "../../components/icons";
import { SiteFooter } from "../../components/site-footer";
import { SiteHeader } from "../../components/site-header";
import { getDigests } from "../../lib/papers";

export const metadata: Metadata = { title: "Digests" };

export default async function DigestsPage() {
  const digests = await getDigests();
  return (
    <main>
      <SiteHeader />
      <section className="ranking-hero page-shell">
        <div>
          <p className="mono-label">Snapshots</p>
          <h1 className="display-serif text-balance">Daily and weekly digests.</h1>
          <p className="text-pretty">A short, honest read of what arrived, what looks like a breakthrough, and what it connects to in your knowledge base.</p>
        </div>
      </section>
      <section className="digest-list page-shell">
        {digests.map((digest) => (
          <Link key={`${digest.day}-${digest.kind}`} href={`/digests/${digest.day}-${digest.kind}`} className="digest-row focus-ring">
            <span className="mono-label">{digest.day} · {digest.kind}</span>
            <strong className="display-serif text-balance">{digest.headline ?? `${digest.data.paper_count} papers analysed`}</strong>
            <span>{digest.data.picks.length} picks <ArrowIcon /></span>
          </Link>
        ))}
        {digests.length === 0 ? <p className="muted-note">No digests yet. Run <code>chimera run</code>.</p> : null}
      </section>
      <SiteFooter />
    </main>
  );
}
