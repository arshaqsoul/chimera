"use client";

import { API_BASE_URL } from "../lib/public-storage";

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <main className="page-shell offline">
      <p className="mono-label">Chimera can&apos;t reach its data</p>
      <h1 className="display-serif text-balance">Start the local API, then reload.</h1>
      <p className="text-pretty">
        The dashboard reads from <code>{API_BASE_URL}</code>. In the project folder run <code>chimera serve</code> (or <code>scripts\serve.ps1</code> on Windows),
        and make sure you have run <code>chimera run</code> at least once so there is something to show.
      </p>
      <pre>{error.message}</pre>
      <button type="button" className="chimera-button" onClick={() => reset()}>Try again</button>
    </main>
  );
}
