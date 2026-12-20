import Link from "next/link";
import { formatMonthYear, formatScore, type PaperCardData } from "../lib/paper-shared";
import { paperHref } from "../lib/paper-url";

export function PaperCard({ paper, accent = "magenta" }: { paper: PaperCardData; accent?: "magenta" | "yellow" | "cyan"; eager?: boolean }) {
  return (
    <Link href={paperHref(paper)} className={`paper-card paper-shadow focus-ring accent-${accent}`}>
      <span className="corner-fold" />
      <span className="mono-label">
        {paper.lab ?? paper.venue ?? "Research"}
        {paper.score !== null && paper.score !== undefined ? ` · ${formatScore(paper.score)}` : ""}
      </span>
      <h3 className="display-serif text-balance">{paper.title}</h3>
      <time dateTime={paper.publishedAt}>{formatMonthYear(paper.publishedAt)}</time>
    </Link>
  );
}
