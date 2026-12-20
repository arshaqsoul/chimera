import { formatScore } from "../lib/paper-shared";

/** Breakthrough score pill. Turns hot at or above the configured threshold. */
export function ScoreBadge({ score, threshold = 7 }: { score: number | null | undefined; threshold?: number }) {
  if (score === null || score === undefined) return <span className="score-badge score-none" title="Not analysed yet">–</span>;
  const tier = score >= threshold ? "hot" : score >= threshold - 1.5 ? "warm" : "cool";
  return (
    <span className={`score-badge score-${tier}`} title={`Breakthrough score ${formatScore(score)} (threshold ${threshold})`}>
      {formatScore(score)}
    </span>
  );
}
