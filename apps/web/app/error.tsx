"use client";

import { useEffect } from "react";

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => { console.error("Vectra route error:", error); }, [error]);
  return <main className="shell"><section className="panel" style={{ maxWidth: 620, margin: "12vh auto", padding: 28 }}>
    <div className="eyebrow">Vectra / recovery</div>
    <h1 style={{ fontSize: 30, margin: "12px 0" }}>That view hit a snag.</h1>
    <p className="sub">Your locally saved collection and decks have not been intentionally changed. Try loading this view again.</p>
    <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 20 }}>
      <button className="primary-button" onClick={() => reset()}>Try again</button>
      <a className="secondary-button" href="/">Return to dashboard</a>
    </div>
    {error.digest && <p className="helper-text">Reference: {error.digest}</p>}
  </section></main>;
}
