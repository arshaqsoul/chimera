// Reads the hosted snapshot's shard files (written by src/chimera/snapshot.py).

/** [slug, title, lab, authors, topics] */
export type SearchEntry = [string, string, string, string, string];
export type SearchShard = { t: Record<string, number[]>; p: SearchEntry[] };
type Manifest = { version: number; papers: number; search: number };

/** 32-bit FNV-1a over UTF-8, as in snapshot.py. */
export function fnv1a(text: string): number {
  let hash = 0x811c9dc5;
  for (const byte of new TextEncoder().encode(text)) hash = Math.imul(hash ^ byte, 0x01000193);
  return hash >>> 0;
}

export function searchWords(text: string): string[] {
  const plain = text.normalize("NFKD").replace(/\p{Mark}/gu, "").toLowerCase();
  return (plain.match(/[\p{L}\p{N}]+/gu) ?? []).filter((word) => word.length >= 2);
}

export async function unpack(bytes: Uint8Array): Promise<unknown> {
  if (bytes[0] !== 0x1f || bytes[1] !== 0x8b) return JSON.parse(new TextDecoder().decode(bytes));
  const stream = new Blob([bytes as BlobPart]).stream().pipeThrough(new DecompressionStream("gzip"));
  return JSON.parse(await new Response(stream).text());
}

/** Entries holding every word, drawn from every word's list: a common word's list is cut short, a rare one's is not. */
export function matchEntries(words: string[], shards: SearchShard[]): SearchEntry[] {
  const candidates = new Map<string, SearchEntry>();
  words.forEach((word, i) => {
    const shard = shards[i]!;
    // exact word first, so its best papers lead
    const keys = Object.keys(shard.t).filter((key) => key !== word && key.startsWith(word));
    for (const key of [word, ...keys]) {
      for (const hit of shard.t[key] ?? []) candidates.set(shard.p[hit]![0], shard.p[hit]!);
    }
  });
  return [...candidates.values()].filter((entry) => {
    const have = searchWords(entry.slice(1).join(" "));
    return words.every((word) => have.some((h) => h.startsWith(word)));
  });
}

async function load<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} returned ${response.status}`);
  return (await unpack(new Uint8Array(await response.arrayBuffer()))) as T;
}

export async function fetchPaperRecord<T>(dataUrl: string, slug: string): Promise<T | undefined> {
  const { papers } = await load<Manifest>(`${dataUrl}/shards.json`);
  const shard = await load<Record<string, T>>(`${dataUrl}/p/${fnv1a(slug) % papers}.json.gz`);
  return Object.hasOwn(shard, slug) ? shard[slug] : undefined;
}

export async function searchShards(dataUrl: string, query: string): Promise<SearchEntry[]> {
  // the longest words are the most selective; three downloads are enough
  const words = searchWords(query).sort((a, b) => b.length - a.length).slice(0, 3);
  if (!words.length) return [];
  const { search } = await load<Manifest>(`${dataUrl}/shards.json`);
  const shards = await Promise.all(words.map((w) => load<SearchShard>(`${dataUrl}/s/${fnv1a(w.slice(0, 3)) % search}.json.gz`)));
  return matchEntries(words, shards);
}
