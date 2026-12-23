import Link from "next/link";
import { OldPaperLink } from "../components/old-paper-link";

export default function NotFound() {
  return (
    <main className="page-shell">
      <OldPaperLink />
      <p className="lineage-note">Nothing here. <Link href="/">Back to the radar</Link></p>
    </main>
  );
}
