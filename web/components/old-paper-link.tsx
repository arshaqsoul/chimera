"use client";

import { useEffect } from "react";

/** Sends links from before the single paper page (/papers/<slug>) to /paper/?id=<slug>. */
export function OldPaperLink() {
  useEffect(() => {
    if (process.env.NEXT_PUBLIC_CHIMERA_STATIC !== "1") return;
    const hit = window.location.pathname.match(/^(.*)\/papers\/([a-z0-9-]+)\/?$/);
    if (hit) window.location.replace(`${hit[1]}/paper/?id=${hit[2]}`);
  }, []);
  return null;
}
