// Where the dashboard reads its data. Locally this is the Chimera API (`chimera serve`);
// for a static Cloudflare Pages snapshot it is the exported JSON copied next to the site (`/export`).
const trim = (value: string) => value.replace(/\/$/, "");

export const IS_STATIC = process.env.NEXT_PUBLIC_CHIMERA_STATIC === "1";

/** Base of the writable API (ideas, collisions). */
export const API_BASE_URL = trim(process.env.NEXT_PUBLIC_CHIMERA_API ?? "http://127.0.0.1:8787");

/** Where the browser fetches read-only JSON from (search index, ideas). */
export const DATA_BASE_URL = trim(process.env.NEXT_PUBLIC_CHIMERA_DATA_URL ?? `${API_BASE_URL}/export`);

/** Where the Next.js server fetches from at render/build time (can differ from the browser's URL). */
const SERVER_DATA_URL = trim(process.env.CHIMERA_DATA_URL ?? DATA_BASE_URL);

export const PAPER_CATALOG_URL = `${SERVER_DATA_URL}/catalog.json`;
export const HOMEPAGE_DATA_URL = `${SERVER_DATA_URL}/homepage.json`;
export const DIGESTS_URL = `${SERVER_DATA_URL}/digests.json`;
export const SUPERVISORS_URL = `${SERVER_DATA_URL}/supervisors.json`;
export const IDEAS_URL = `${SERVER_DATA_URL}/ideas.json`;
export const SERVER_SEARCH_INDEX_URL = `${SERVER_DATA_URL}/search-index.json`;
export const SEARCH_INDEX_URL = `${DATA_BASE_URL}/search-index.json`;
export const BROWSER_IDEAS_URL = `${DATA_BASE_URL}/ideas.json`;

export function paperSummaryUrl(paperId: string) {
  return `${SERVER_DATA_URL}/papers/${encodeURIComponent(paperId)}/summary.json`;
}

export function topicArtUrl(topicId: string) {
  return `/art/${encodeURIComponent(topicId)}`;
}

/** Fetch options: fresh enough for a live local dashboard, fully cached for a static export. */
export const FETCH_OPTIONS: RequestInit & { next: { revalidate: number | false } } = {
  next: { revalidate: IS_STATIC ? false : 15 },
};

export const PROFILE_COOKIE = "chimera-profile";

/** The profile this browser has selected ("" = whichever the server has active). Browser only. */
export function clientProfile(): string {
  if (typeof document === "undefined" || IS_STATIC) return "";
  const hit = document.cookie.split("; ").find((c) => c.startsWith(`${PROFILE_COOKIE}=`));
  return hit ? decodeURIComponent(hit.slice(PROFILE_COOKIE.length + 1)) : "";
}

/** Adds ?profile= to a Chimera URL so the API answers for the selected profile. */
export function withProfile(url: string, profile = clientProfile()): string {
  if (!profile || !/^https?:/i.test(url)) return url;
  return `${url}${url.includes("?") ? "&" : "?"}profile=${encodeURIComponent(profile)}`;
}
