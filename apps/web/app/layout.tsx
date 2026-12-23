import type { Metadata, Viewport } from "next";
import "./globals.css";
import ServiceWorkerRegistration from "./sw-register";

export const metadata: Metadata = {
  title: "Vectra Optima — MTG Speculation Intelligence",
  description: "Find evidence-backed card entries, manage positions, and compare profitable exits.",
  applicationName: "Vectra Optima",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/vectra-mark.svg", apple: "/vectra-mark.svg" },
};

export const viewport: Viewport = {
  themeColor: "#090d18",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body><ServiceWorkerRegistration />{children}</body>
    </html>
  );
}
