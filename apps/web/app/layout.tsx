import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Vectra — Collectibles Market Intelligence",
  description: "Understand what moved, why it moved, and what may move next.",
  applicationName: "Vectra",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/vectra-mark.svg", apple: "/vectra-mark.svg" },
  themeColor: "#090d18",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
