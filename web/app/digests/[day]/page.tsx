import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ScoreBadge } from "../../../components/score-badge";
import { SiteFooter } from "../../../components/site-footer";
import { SiteHeader } from "../../../components/site-header";
import { getDigests, getPaperCatalog } from "../../../lib/papers";
import { paperHref } from "../../../lib/paper-url";

type Props = { params: Promise<{ day: string }> };

export async function generateStaticParams() {
  const params = (await getDigests()).map((d) => ({ day: `${d.day}-${d.kind}` }));
  // A static export needs at least one route; with no digests yet this placeholder renders a 404.
  return params.length ? params : [{ day: "none" }];
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { day } = await params;
  return { title: `Digest ${day}` };
}

export default async function DigestPage({ params }: Props) {
  const { day } = await params;
  const [digests, { papers }] = await Promise.all([getDigests(), getPaperCatalog()]);
  const digest = digests.find((d) => `${d.day}-${d.kind}` === day);
  if (!digest) notFound();
  const { data } = digest;
  const bySourceId = new Map(papers.map((p) => [p.id, p]));
  const href = (id: string) => { const p = bySourceId.get(id); return p ? paperHref(p) : null; };

  return (
    <main>
      <SiteHeader />
      <article className="digest-page page-shell">
        <p className="mono-label">{digest.kind} digest · {digest.day} · {data.paper_count} papers analysed</p>
        <h1 className="display-serif text-balance">{data.headline ?? "Research digest"}</h1>
        {data.narrative ? <p className="digest-lede text-pretty">{data.narrative}</p> : null}

        <section aria-labelledby="picks">
          <h2 id="picks" className="mono-label">{data.has_breakthroughs ? "Breakthrough watch" : "Top picks (nothing crossed the bar)"}</h2>
          {data.picks.map((pick) => (
            <div key={pick.id} className="digest-pick">
              <h3 className="display-serif text-balance"><ScoreBadge score={pick.score} threshold={data.threshold} /> {href(pick.id) ? <Link href={href(pick.id)!}>{pick.title}</Link> : pick.title}</h3>
              <p className="text-pretty">{pick.summary}</p>
              {pick.why ? <p className="why-line text-pretty"><b>Why:</b> {pick.why}</p> : null}
              {pick.mechanism ? <p className="text-pretty"><b>Core mechanism:</b> {pick.mechanism}</p> : null}
              {pick.builds_on && pick.builds_on.length > 0 ? <p className="muted-note">Builds on / close to: {pick.builds_on.map((b) => b.title).join(" · ")}</p> : null}
            </div>
          ))}
        </section>

        {data.sections.map((section) => (
          <section key={section.section} aria-label={section.label}>
            <h2 className="mono-label">{section.label} ({section.total})</h2>
            <ul className="digest-section-list">
              {section.papers.map((p) => (
                <li key={p.id}>
                  <ScoreBadge score={p.score} threshold={data.threshold} />{" "}
                  {href(p.id) ? <Link href={href(p.id)!}>{p.title}</Link> : p.title}
                </li>
              ))}
            </ul>
          </section>
        ))}

        {data.ideas.length > 0 ? (
          <section aria-label="New collisions">
            <h2 className="mono-label">New collisions</h2>
            <ul className="digest-section-list">{data.ideas.map((i) => <li key={i.id}><Link href="/ideas">{i.title}</Link></li>)}</ul>
          </section>
        ) : null}
      </article>
      <SiteFooter />
    </main>
  );
}
