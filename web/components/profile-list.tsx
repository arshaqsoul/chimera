"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { API_BASE_URL, IS_STATIC, clientProfile } from "../lib/public-storage";
import { setProfileCookie, type ProfileInfo } from "./profile-switcher";

export function ProfileList() {
  const router = useRouter();
  const [profiles, setProfiles] = useState<ProfileInfo[]>([]);
  const [active, setActive] = useState("");
  const [error, setError] = useState("");
  const [mine, setMine] = useState("");

  useEffect(() => {
    if (IS_STATIC) return;
    fetch(`${API_BASE_URL}/api/profiles`)
      .then((r) => r.json())
      .then((d: { profiles: ProfileInfo[]; active: string }) => {
        setProfiles(d.profiles);
        setActive(d.active);
        setMine(clientProfile() || d.active);
      })
      .catch(() => setError(`Could not reach ${API_BASE_URL}. Is chimera serve running?`));
  }, []);

  if (IS_STATIC) return <p>The hosted snapshot shows a single profile. Switch profiles in the local dashboard.</p>;

  function view(slug: string) {
    setProfileCookie(slug);
    router.push("/");
    router.refresh();
  }

  async function makeActive(slug: string) {
    const r = await fetch(`${API_BASE_URL}/api/profiles/active`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ slug }) });
    if (r.ok) setActive(slug);
  }

  return (
    <section className="profile-grid">
      {error ? <p className="collide-message error">{error}</p> : null}
      {profiles.map((p) => (
        <article key={p.slug} className={`profile-card accent-${p.accent}${p.slug === mine ? " current" : ""}`}>
          <h2>{p.name}{p.slug === mine ? <span className="chip">viewing</span> : null}{p.slug === active ? <span className="chip">CLI default</span> : null}</h2>
          <p className="text-pretty">{p.description || "No description."}</p>
          <p className="mono-label">{p.papers} papers · {p.analyzed} analysed · {p.ideas} ideas</p>
          <div className="profile-actions">
            <button type="button" className="chimera-button" onClick={() => view(p.slug)}>View</button>
            {p.slug !== active ? <button type="button" className="chimera-button ghost" onClick={() => makeActive(p.slug)}>Make CLI default</button> : null}
            {p.slug !== "default" ? <Link className="chimera-button ghost" href={`/profiles/new?edit=${encodeURIComponent(p.slug)}`}>Edit</Link> : null}
          </div>
          {p.papers === 0 ? <p className="hint">Empty so far. Fetch its papers with <code>chimera --profile {p.slug} run</code>.</p> : null}
        </article>
      ))}
      <Link href="/profiles/new" className="profile-card profile-new"><span>+ Create a profile</span></Link>
    </section>
  );
}
