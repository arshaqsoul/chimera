import type { Metadata } from "next";
import { SiteHeader } from "../../components/site-header";
import { SiteFooter } from "../../components/site-footer";
import { ProfileList } from "../../components/profile-list";

export const metadata: Metadata = { title: "Profiles" };

export default function ProfilesPage() {
  return (
    <>
      <SiteHeader />
      <main className="page-shell profile-page">
        <p className="mono-label">Profiles</p>
        <h1 className="display-serif">Research profiles</h1>
        <p className="lede text-pretty">
          Each profile has its own interests, sources, scoring rules, papers and vault. Switching shows only that profile&apos;s papers.
          Papers for a new profile appear after you run <code>chimera run</code> for it.
        </p>
        <ProfileList />
      </main>
      <SiteFooter />
    </>
  );
}
