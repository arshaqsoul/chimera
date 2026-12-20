import { cache } from "react";
import type { Paper, PaperListing } from "./paper-shared";
import { buildPaperSlugMap } from "./paper-url";
import {
  DIGESTS_URL,
  FETCH_OPTIONS,
  HOMEPAGE_DATA_URL,
  IDEAS_URL,
  SUPERVISORS_URL,
  PAPER_CATALOG_URL,
  SERVER_SEARCH_INDEX_URL,
  IS_STATIC,
  PROFILE_COOKIE,
  withProfile,
  paperSummaryUrl,
} from "./public-storage";

export type { Paper, PaperListing } from "./paper-shared";
export { formatCompactNumber, formatMonthYear, formatScore, topicLabel } from "./paper-shared";

type PaperCatalogData = { schemaVersion: number; generatedAt: string; papers: PaperListing[] };

export type HomepageData = {
  schemaVersion: number;
  generatedAt: string;
  profile?: { slug: string; name: string; description: string; accent: string };
  breakthroughs: PaperListing[];
  trending: PaperListing[];
  newest: PaperListing[];
  sectionCounts: Record<string, number>;
  topicCounts: Record<string, number>;
  monthCounts: Record<string, number>;
  stats: { papers: number; analyzed: number; breakthroughs: number; ideas: number; threshold: number };
  latestDigest: { day: string; kind: string; headline: string | null } | null;
};

export type PaperDetails = {
  paper: Paper;
  relatedPapers: PaperListing[];
  ideas: Array<{ id: string; title: string; status: string }>;
};

export type ResolvedPaperRoute = { sourceId: string; slug: string; listing: PaperListing };

export type DigestPick = {
  id: string;
  title: string;
  score: number | null;
  topic: string | null;
  summary: string | null;
  why: string | null;
  url: string | null;
  mechanism: string | null;
  builds_on?: Array<{ id: string; title: string; similarity: number }>;
};

export type DigestData = {
  day: string;
  kind: "daily" | "weekly";
  paper_count: number;
  threshold: number;
  has_breakthroughs: boolean;
  headline: string | null;
  narrative: string | null;
  picks: DigestPick[];
  sections: Array<{ section: string; label: string; total: number; papers: DigestPick[] }>;
  ideas: Array<{ id: string; title: string; paper_ids: string[] }>;
};

export type Digest = { day: string; kind: "daily" | "weekly"; headline: string | null; markdown: string; data: DigestData };

export type IdeaPaper = { id: string; slug: string; title: string; topic: string | null };
export type Idea = {
  id: string;
  title: string;
  kind: "collision" | "user" | "claude";
  body: string;
  data: { pitch?: string; insight?: string; third_problem?: string; target?: string | null; scores?: Record<string, number> };
  tags: string[];
  status: string;
  rating: number | null;
  notes: string;
  createdAt: number;
  updatedAt: number;
  papers: IdeaPaper[];
};

/** Server side: the profile chosen in the header switcher (cookie). Static exports always hold one profile. */
async function serverProfile(): Promise<string> {
  if (IS_STATIC) return "";
  try {
    const { cookies } = await import("next/headers");
    return (await cookies()).get(PROFILE_COOKIE)?.value ?? "";
  } catch (error) {
    if (String(error).includes("generateStaticParams")) return ""; // seeding params at build time has no request
    throw error; // Next uses this exception to mark the page dynamic
  }
}

async function getJson<T>(url: string): Promise<T | undefined> {
  if (!/^https?:/i.test(url)) {
    // Static build: the snapshot JSON sits in web/public (e.g. /export/catalog.json); read it from disk.
    const { readFile } = await import("node:fs/promises");
    const path = await import("node:path");
    try {
      return JSON.parse(await readFile(path.join(process.cwd(), "public", decodeURIComponent(url)), "utf-8")) as T;
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return undefined;
      throw error;
    }
  }
  const profile = await serverProfile();
  const response = await fetch(withProfile(url, profile), FETCH_OPTIONS);
  if (response.status === 404) return undefined;
  if (!response.ok) throw new Error(`Chimera data request failed: ${url} returned ${response.status}`);
  return (await response.json()) as T;
}

async function mustGetJson<T>(url: string): Promise<T> {
  const data = await getJson<T>(url);
  if (data === undefined) throw new Error(`Chimera data not found: ${url}`);
  return data;
}

export const getPaperCatalog = cache(() => mustGetJson<PaperCatalogData>(PAPER_CATALOG_URL));
export const getHomepageData = cache(() => mustGetJson<HomepageData>(HOMEPAGE_DATA_URL));
export const getDigests = cache(async () => (await mustGetJson<{ digests: Digest[] }>(DIGESTS_URL)).digests);
export const getIdeas = cache(async () => (await mustGetJson<{ ideas: Idea[] }>(IDEAS_URL)).ideas);

const getPaperRoutes = cache(async (): Promise<ResolvedPaperRoute[]> => {
  const { papers } = await getPaperCatalog();
  const slugs = buildPaperSlugMap(papers);
  return papers.map((listing) => ({ sourceId: listing.id, slug: slugs.get(listing.id)!, listing }));
});

export const resolvePaperRoute = cache(async (identifier: string): Promise<ResolvedPaperRoute | undefined> => {
  const routes = await getPaperRoutes();
  const hit = routes.find((route) => route.sourceId === identifier) ?? routes.find((route) => route.slug === identifier);
  if (hit) return hit;
  // Older papers (indexed, not in the recent catalog) are resolved through the search index.
  const index = await getJson<{ papers: Array<{ id: string; slug: string; title: string }> }>(SERVER_SEARCH_INDEX_URL);
  const entry = index?.papers.find((p) => p.id === identifier || p.slug === identifier);
  if (!entry) return undefined;
  const details = await getPaperDetails(entry.id);
  if (!details) return undefined;
  return { sourceId: entry.id, slug: entry.slug, listing: details.paper };
});

export const getPaperDetails = cache(async (id: string): Promise<PaperDetails | undefined> => {
  const data = await getJson<{ paper: Paper; relatedPapers?: PaperListing[]; ideas?: PaperDetails["ideas"] }>(paperSummaryUrl(id));
  if (!data) return undefined;
  return { paper: data.paper, relatedPapers: data.relatedPapers ?? [], ideas: data.ideas ?? [] };
});

export type SupervisorBridge = { paper_id: string; paper_title: string | null; paper_score: number | null; work_title: string; work_year: number | null; work_url: string | null; similarity: number };
export type SupervisorWork = { id: string; title: string; year: number | null; venue: string | null; url: string | null };
export type Supervisor = {
  id: string; name: string; areas: string; score: number; interest_fit: number; reading_overlap: number;
  domains: string[]; topics: string[]; works_count: number | null; openalex_id: string | null; have_works: number;
  bridges: SupervisorBridge[]; recent_works: SupervisorWork[];
};
export type Pitch = {
  id: string; supervisor_id: string; supervisor: string; title: string; status: string; notes: string; created_at: number;
  data: { problem?: string; approach?: string; why_this_supervisor?: string; first_year_plan?: string; risks?: string };
};
export type SupervisorData = { program?: string; domains?: string[]; supervisors: Supervisor[]; pitches: Pitch[] };

export const getSupervisors = cache(async (): Promise<SupervisorData> => {
  try {
    return (await getJson<SupervisorData>(SUPERVISORS_URL)) ?? { supervisors: [], pitches: [] };
  } catch {
    return { supervisors: [], pitches: [] };
  }
});
