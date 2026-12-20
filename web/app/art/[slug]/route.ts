import { TOPIC_SECTIONS, TOPIC_TAXONOMY } from "../../../lib/topic-taxonomy";

const PALETTES: Record<string, [string, string, string]> = {
  cyan: ["#00afaa", "#0a3d62", "#9ff3ee"],
  violet: ["#6c4cff", "#1b1340", "#d3c8ff"],
  orange: ["#ff7a1a", "#4a1d00", "#ffd4ad"],
  pink: ["#ee3f8f", "#3d0a24", "#ffc2dd"],
  blue: ["#2f63ff", "#0b1b4d", "#c7d6ff"],
  yellow: ["#f2c600", "#4a3c00", "#fff0a6"],
  red: ["#d62f12", "#3d0b02", "#ffc4b8"],
};

export function generateStaticParams() {
  return [...TOPIC_SECTIONS.map((s) => ({ slug: s.slug })), ...TOPIC_TAXONOMY.map((t) => ({ slug: t.slug }))];
}

function hash(value: string) {
  let h = 2166136261;
  for (const ch of value) h = Math.imul(h ^ ch.codePointAt(0)!, 16777619);
  return h >>> 0;
}

export async function GET(_request: Request, { params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const topic = TOPIC_TAXONOMY.find((t) => t.slug === slug);
  const section = TOPIC_SECTIONS.find((s) => s.slug === (topic?.section ?? slug));
  const [a, b, c] = PALETTES[section?.accent ?? "blue"] ?? PALETTES.blue!;
  const h = hash(slug);
  const rings = Array.from({ length: 7 }, (_, i) => {
    const cx = 80 + ((h >> (i * 3)) % 440);
    const cy = 60 + ((h >> (i * 2 + 1)) % 280);
    const r = 24 + ((h >> (i + 2)) % 90);
    return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${c}" stroke-opacity="${0.18 + (i % 3) * 0.1}" stroke-width="${1 + (i % 3)}"/>`;
  }).join("");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 400" preserveAspectRatio="xMidYMid slice"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect width="600" height="400" fill="url(#g)"/>${rings}</svg>`;
  return new Response(svg, { headers: { "Content-Type": "image/svg+xml", "Cache-Control": "public, max-age=86400" } });
}
