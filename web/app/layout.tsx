import type { Metadata } from "next";
import "./globals.css";
import "./chimera.css";

export const metadata: Metadata = {
  title: { default: "Chimera: AI research radar", template: "%s | Chimera" },
  description: "A private radar for new AI research: efficient and local inference, post-transformer architectures, agents, and cross-domain ideas.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" data-scroll-behavior="smooth">
      <body>{children}</body>
    </html>
  );
}
