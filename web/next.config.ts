import type { NextConfig } from "next";

const isDevelopment = process.env.NODE_ENV === "development";
const isStatic = process.env.STATIC_EXPORT === "1";
// Multi-profile static site: one build per profile, each served under /<slug> (see deploy/cloudflare/deploy.ps1).
const staticBasePath = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const apiOrigin = new URL(process.env.NEXT_PUBLIC_CHIMERA_API ?? "http://127.0.0.1:8787").origin;
const dataOrigin = process.env.NEXT_PUBLIC_CHIMERA_DATA_URL?.startsWith("http") ? new URL(process.env.NEXT_PUBLIC_CHIMERA_DATA_URL).origin : "";

// The dashboard only talks to its own origin and the Chimera API. No analytics, no third-party scripts.
const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDevelopment ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' blob: data:",
  "font-src 'self' data:",
  `connect-src 'self' ${apiOrigin} ${dataOrigin} ws://localhost:* ws://127.0.0.1:*`.trim(),
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  "manifest-src 'self'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: contentSecurityPolicy },
  { key: "Permissions-Policy", value: "camera=(), geolocation=(), microphone=(), payment=(), usb=()" },
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Robots-Tag", value: "noindex, nofollow" },
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  turbopack: { root: import.meta.dirname },
  poweredByHeader: false,
  ...(isStatic ? { output: "export" as const, ...(staticBasePath ? { basePath: staticBasePath } : {}), trailingSlash: true, images: { unoptimized: true } } : {}),
  // `headers()` is not supported by a static export; deploy/cloudflare/_headers carries the same policy there.
  ...(isStatic ? {} : { async headers() { return [{ source: "/:path*", headers: securityHeaders }]; } }),
};

export default nextConfig;
