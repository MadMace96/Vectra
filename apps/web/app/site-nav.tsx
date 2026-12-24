"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export default function SiteNav({ status = "Market intelligence" }: { status?: string }) {
  const pathname = usePathname();
  const links = [
    { href: "/", label: "Spec dashboard" },
    { href: "/collection", label: "Collection" },
    { href: "/decks", label: "Decks" },
  ];
  return (
    <header className="topbar">
      <Link className="brand" href="/">
        <img className="brand-mark" src="/vectra-mark.svg" alt="" />
        <span>VECTRA OPTIMA</span>
      </Link>
      <nav className="nav" aria-label="Main navigation">
        {links.map((link) => {
          const active = link.href === "/" ? pathname === "/" : pathname === link.href || pathname.startsWith(link.href + "/");
          return <Link key={link.href} href={link.href} aria-current={active ? "page" : undefined}>{link.label}</Link>;
        })}
      </nav>
      <span className="status">{status}</span>
    </header>
  );
}
