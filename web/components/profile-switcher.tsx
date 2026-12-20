"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { API_BASE_URL, IS_STATIC, PROFILE_COOKIE, clientProfile } from "../lib/public-storage";

export type ProfileInfo = { slug: string; name: string; description: string; accent: string; active: boolean; papers: number; analyzed: number; ideas: number };

export function setProfileCookie(slug: string) {
  document.cookie = `${PROFILE_COOKIE}=${encodeURIComponent(slug)}; path=/; max-age=31536000; samesite=lax`;
}

/** Header dropdown: pick which research profile the whole dashboard shows. */
export function ProfileSwitcher() {
  const router = useRouter();
  const [profiles, setProfiles] = useState<ProfileInfo[]>([]);
  const [current, setCurrent] = useState("");

  useEffect(() => {
    if (IS_STATIC) {
      // Static snapshot: profiles.json lists every exported profile; each one lives under /<slug>/.
      fetch("/export/profiles.json")
        .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
        .then((data: { default: string; profiles: ProfileInfo[] }) => {
          setProfiles(data.profiles);
          setCurrent(process.env.NEXT_PUBLIC_CHIMERA_PROFILE || data.default);
        })
        .catch(() => setProfiles([]));
      return;
    }
    fetch(`${API_BASE_URL}/api/profiles`)
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((data: { profiles: ProfileInfo[]; active: string }) => {
        setProfiles(data.profiles);
        const chosen = clientProfile();
        setCurrent(data.profiles.some((p) => p.slug === chosen) ? chosen : data.active);
      })
      .catch(() => setProfiles([]));
  }, []);

  if (profiles.length < (IS_STATIC ? 2 : 1)) return null;

  function change(slug: string) {
    if (IS_STATIC) {
      window.location.assign(`/${encodeURIComponent(slug)}/`);
      return;
    }
    if (slug === "__new") {
      router.push("/profiles/new");
      return;
    }
    setProfileCookie(slug);
    setCurrent(slug);
    router.refresh();
    router.push("/");
  }

  return (
    <div className="profile-switcher">
      <label className="sr-only" htmlFor="profile-select">Research profile</label>
      <select id="profile-select" className="focus-ring" value={current} onChange={(e) => change(e.target.value)}>
        {profiles.map((p) => (
          <option key={p.slug} value={p.slug}>{p.name}</option>
        ))}
        {!IS_STATIC && <option value="__new">+ New profile…</option>}
      </select>
      {!IS_STATIC && <Link href="/profiles" className="profile-manage focus-ring" aria-label="Manage profiles">⚙</Link>}
    </div>
  );
}
