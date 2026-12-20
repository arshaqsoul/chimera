"use client";

import Link from "next/link";
import { useState } from "react";
import { API_BASE_URL, IS_STATIC, withProfile } from "../lib/public-storage";

/** Asks the local API to pair this paper with its best cross-field partner and draft a hybrid idea. */
export function CollideButton({ paperId }: { paperId: string }) {
  const [state, setState] = useState<"idle" | "working" | "done" | "error">("idle");
  const [message, setMessage] = useState("");

  if (IS_STATIC) return null;

  async function run() {
    setState("working");
    setMessage("Thinking with your local model. This can take a minute or two.");
    try {
      const response = await fetch(withProfile(`${API_BASE_URL}/api/collide`), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ a: paperId, n: 1 }),
      });
      if (!response.ok) throw new Error((await response.json().catch(() => ({ detail: response.statusText }))).detail ?? response.statusText);
      const made = (await response.json()) as Array<{ title: string }>;
      setState("done");
      setMessage(made.length ? `Saved: ${made[0]?.title}` : "No unexplored partner found for this paper yet.");
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "Collision failed");
    }
  }

  return (
    <div className="collide-box">
      <button type="button" className="chimera-button" onClick={run} disabled={state === "working"}>
        {state === "working" ? "Colliding…" : "Collide with another field"}
      </button>
      {message ? <p className={`collide-message ${state}`} role="status">{message}{state === "done" ? <> <Link href="/ideas">Open the collider</Link></> : null}</p> : null}
    </div>
  );
}
