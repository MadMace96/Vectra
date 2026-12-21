import type { Metadata } from "next";
import "./globals.css";
import ServiceWorkerRegistration from "./sw-register";

export const metadata: Metadata = {
  title: "MERX — Collectibles Market Intelligence",
  description: "Understand what moved, why it moved, and what may move next.",
  applicationName: "MERX",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/merx-mark.svg", apple: "/merx-mark.svg" },
  themeColor: "#090d18",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body><ServiceWorkerRegistration />{children}</body>
    </html>
  );
}
