import Link from "next/link";

export function SiteFooter({ note }: { note?: string }) {
  return (
    <footer className="site-footer page-shell">
      <span className="footer-note">Chimera · your private AI research radar</span>
      <span>{note ?? "Summaries are machine-generated from public papers. Verify before you build."}</span>
      <span>Thank you to arXiv for use of its open access interoperability.</span>
      <Link href="/">Back to the radar ↑</Link>
    </footer>
  );
}
