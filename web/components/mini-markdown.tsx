import { Fragment } from "react";

/** Tiny, safe renderer for the markdown Chimera writes (paragraphs, bullet lists, **bold**, _italic_). No HTML injection. */
function inline(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*|_[^_]+_)/g).filter(Boolean);
  return parts.map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={index}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("_") && part.endsWith("_") && part.length > 2) return <em key={index}>{part.slice(1, -1)}</em>;
    return <Fragment key={index}>{part}</Fragment>;
  });
}

export function MiniMarkdown({ text, className }: { text: string; className?: string }) {
  const blocks: Array<{ type: "p" | "ul"; lines: string[] }> = [];
  for (const raw of text.replaceAll("\r\n", "\n").split("\n")) {
    const line = raw.trim();
    if (!line) {
      blocks.push({ type: "p", lines: [] });
      continue;
    }
    const bullet = line.match(/^[-*]\s+(.*)$/);
    const last = blocks[blocks.length - 1];
    if (bullet) {
      if (last && last.type === "ul") last.lines.push(bullet[1] ?? "");
      else blocks.push({ type: "ul", lines: [bullet[1] ?? ""] });
    } else if (last && last.type === "p") {
      last.lines.push(line);
    } else {
      blocks.push({ type: "p", lines: [line] });
    }
  }
  return (
    <div className={className}>
      {blocks.filter((b) => b.lines.length > 0).map((block, index) =>
        block.type === "ul" ? (
          <ul key={index}>{block.lines.map((line, i) => <li key={i}>{inline(line)}</li>)}</ul>
        ) : (
          <p key={index} className="text-pretty">{inline(block.lines.join(" "))}</p>
        ),
      )}
    </div>
  );
}
