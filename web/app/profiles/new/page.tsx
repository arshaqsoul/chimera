import type { Metadata } from "next";
import { SiteHeader } from "../../../components/site-header";
import { SiteFooter } from "../../../components/site-footer";
import { ProfileForm } from "../../../components/profile-form";

export const metadata: Metadata = { title: "New profile" };

export default function NewProfilePage() {
  return (
    <>
      <SiteHeader />
      <main className="page-shell profile-page">
        <p className="mono-label">Profiles</p>
        <h1 className="display-serif">Define a research profile</h1>
        <p className="lede text-pretty">
          Describe what this profile should watch for. Chimera creates a separate paper collection for it, seeds its interests, and
          you switch to it from the header. Start from a template or from scratch.
        </p>
        <ProfileForm />
      </main>
      <SiteFooter />
    </>
  );
}
