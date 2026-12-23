"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import type { Paper } from "../lib/paper-shared";
import type { PaperDetails } from "../lib/papers";
import { DATA_BASE_URL } from "../lib/public-storage";
import { fetchPaperRecord } from "../lib/shards";
import { PaperArticle } from "./paper-article";

type PaperRecord = { paper: Partial<Paper>; relatedPapers?: PaperDetails["relatedPapers"]; ideas?: PaperDetails["ideas"] };

/** The exporter drops empty fields to keep shards small; put the defaults back. */
function restore(record: PaperRecord): PaperDetails {
  const paper = { authors: [], topics: [], concepts: [], summary: "", score: null, analyzed: false, ...record.paper } as Paper;
  return { paper, relatedPapers: record.relatedPapers ?? [], ideas: record.ideas ?? [] };
}

export function PaperViewer({ threshold }: { threshold: number }) {
  const slug = useSearchParams().get("id") ?? "";
  const [state, setState] = useState<{ slug: string | null; details?: PaperDetails; error?: string }>({ slug: null });

  useEffect(() => {
    let active = true;
    fetchPaperRecord<PaperRecord>(DATA_BASE_URL, slug)
      .then((record) => {
        if (!active) return;
        setState(record ? { slug, details: restore(record) } : { slug, error: "No paper here by that name." });
        if (record?.paper.title) document.title = `${record.paper.title} | Chimera`;
      })
      .catch((e: Error) => active && setState({ slug, error: `Could not load this paper: ${e.message}` }));
    return () => { active = false; };
  }, [slug]);

  if (state.slug !== slug) return <p className="lineage-note page-shell">Loading…</p>;
  if (!state.details) return <p className="lineage-note page-shell">{state.error}</p>;
  return <PaperArticle details={state.details} threshold={threshold} />;
}
