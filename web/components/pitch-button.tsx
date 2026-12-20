"use client";

import { useState } from "react";
import { API_BASE_URL, IS_STATIC, withProfile } from "../lib/public-storage";

/** Asks the local API to draft PhD pitch angles for one supervisor (uses your local model). */
export function PitchButton({ name }: { name: string }) {
  const [state, setState] = useState<"idle" | "working" | "done" | "error">("idle");
  const [message, setMessage] = useState("");
  if (IS_STATIC) return null;

  async function run() {
    setState("working");
    setMessage("Drafting with your local model. This can take a minute or two.");
    try {
      const response = await fetch(withProfile(`${API_BASE_URL}/api/supervisors/${encodeURIComponent(name)}/pitch?n=3`), { method: "POST" });
      if (!response.ok) throw new Error((await response.json().catch(() => ({ detail: response.statusText }))).detail ?? response.statusText);
      const made = (await response.json()) as unknown[];
      setState("done");
      setMessage(`Saved ${made.length} angles. Reload the page to read them.`);
    } catch (error) {
      setState("error");
      setMessage(error instanceof Error ? error.message : "Could not draft pitches");
    }
  }

  return (
    <div className="collide-box">
      <button type="button" className="chimera-button" onClick={run} disabled={state === "working"}>
        {state === "working" ? "Drafting…" : "Draft pitch angles"}
      </button>
      {message ? <p className={`collide-message ${state}`} role="status">{message}</p> : null}
    </div>
  );
}
