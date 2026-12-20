import type { Metadata } from "next";
import { IdeasBoard } from "../../components/ideas-board";
import { SiteFooter } from "../../components/site-footer";
import { SiteHeader } from "../../components/site-header";
import { getIdeas } from "../../lib/papers";

export const metadata: Metadata = { title: "The collider" };

export default async function IdeasPage() {
  const ideas = await getIdeas();
  return (
    <main>
      <SiteHeader />
      <section className="ranking-hero page-shell">
        <div>
          <p className="mono-label">Ideas / hybrids / your notes</p>
          <h1 className="display-serif text-balance">The collider.</h1>
          <p className="text-pretty">Chimera matches the <em>mechanism</em> of one paper to the <em>problem</em> of a paper from a different field, then drafts a hybrid that might solve a third problem. Rate them, add notes, and bring the promising ones to Claude through the MCP server.</p>
        </div>
        <dl className="ranking-hero-stats">
          <div><dt>Ideas</dt><dd className="tabular-nums">{ideas.length}</dd></div>
          <div><dt>Promising</dt><dd className="tabular-nums">{ideas.filter((i) => i.status === "promising").length}</dd></div>
          <div><dt>Built</dt><dd className="tabular-nums">{ideas.filter((i) => i.status === "built").length}</dd></div>
        </dl>
      </section>
      <IdeasBoard initial={ideas} />
      <SiteFooter note="Ideas are hypotheses generated from paper summaries. Check prior art before you invest." />
    </main>
  );
}
