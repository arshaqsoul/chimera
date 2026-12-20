export type PaperScores = Partial<Record<
  "novelty" | "local_impact" | "architecture_shift" | "agentic_leverage" | "cross_domain" | "goal_fit" | "evidence",
  number
>>;

export type Paper = {
  id: string;
  slug?: string;
  arxivId: string | null;
  title: string;
  authors: string[];
  abstract: string | null;
  publishedAt: string;
  landingUrl: string;
  pdfUrl: string | null;
  pageCount: number | null;
  topics: string[];
  editorialTopics?: string[];
  primaryTopic?: string | null;
  categories: string[];
  upvotes: number | null;
  summary: string;
  lab: string | null;
  citations: number | null;
  githubRepository: string | null;
  githubStars: number | null;
  projectPage: string | null;
  doi: string | null;
  venue: string | null;
  license: string | null;
  // Chimera additions
  score?: number | null;
  why?: string | null;
  analyzed?: boolean;
  isWildcard?: boolean;
  concepts?: string[];
  problem?: string | null;
  problem_evidence?: string | null;
  triage_kind?: string | null;
  mechanism?: string | null;
  limitations?: string | null;
  critique?: string | null;
  scores?: PaperScores;
  status?: string;
};

export type PaperListing = Pick<
  Paper,
  | "id"
  | "slug"
  | "title"
  | "authors"
  | "publishedAt"
  | "landingUrl"
  | "topics"
  | "editorialTopics"
  | "primaryTopic"
  | "upvotes"
  | "summary"
  | "lab"
  | "citations"
  | "githubRepository"
  | "githubStars"
  | "venue"
  | "score"
  | "why"
  | "analyzed"
  | "isWildcard"
  | "concepts"
>;

export type PaperCardData = Pick<Paper, "id" | "slug" | "title" | "publishedAt" | "lab" | "venue"> & { score?: number | null | undefined };

export function formatMonthYear(date: string) {
  const parsed = new Date(date);
  if (Number.isNaN(parsed.getTime())) return "";
  return new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" }).format(parsed);
}

export function formatCompactNumber(value: number | null | undefined) {
  if (value === null || value === undefined) return "n/a";
  return new Intl.NumberFormat("en", { notation: "compact" }).format(value);
}

export function formatScore(value: number | null | undefined) {
  return value === null || value === undefined ? "–" : value.toFixed(1);
}

export function topicLabel(topic: string) {
  return topic.replaceAll("-", " ");
}
