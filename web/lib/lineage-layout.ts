export type LineageConcept = { id: string; name: string; definition: string; family: string };
export type LineageNode = {
  id: string; title: string; year: number; concept: string; others: string[];
  from_abstract: boolean; limitations: string; url: string;
};
export type LineageEdge = { src: string; dst: string; relation: string; quote: string; review: string };
export type LineageData = {
  concepts: LineageConcept[]; nodes: LineageNode[]; edges: LineageEdge[];
  error_rate: { checked: number; wrong: number };
  flagged: { unmatched: string[]; backwards: Array<{ src: string; dst: string }> };
};

export const COLUMN = 130;
export const ROW = 26;
export const LEFT = 120;
export const TOP = 40;

/** Year columns left to right (only years that have papers), one horizontal band per concept family. */
export function layout(nodes: LineageNode[], concepts: LineageConcept[]) {
  const family = new Map(concepts.map((c) => [c.id, c.family]));
  const families = [...new Set(concepts.map((c) => c.family))].filter((f) => nodes.some((n) => family.get(n.concept) === f));
  const years = [...new Set(nodes.map((n) => n.year))].sort((a, b) => a - b);
  const positions = new Map<string, { x: number; y: number }>();
  const bands: Array<{ family: string; top: number; height: number }> = [];
  let top = TOP;
  for (const f of families) {
    const used = new Map<number, number>();
    for (const n of nodes) {
      if (family.get(n.concept) !== f) continue;
      const slot = used.get(n.year) ?? 0;
      used.set(n.year, slot + 1);
      positions.set(n.id, { x: LEFT + years.indexOf(n.year) * COLUMN, y: top + ROW / 2 + slot * ROW });
    }
    const height = Math.max(1, ...used.values()) * ROW + 12;
    bands.push({ family: f, top, height });
    top += height;
  }
  return { positions, bands, years, width: LEFT + years.length * COLUMN + 40, height: top + 10 };
}
