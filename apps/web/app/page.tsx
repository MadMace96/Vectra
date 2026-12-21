const movers = [
  { name: "The One Ring", set: "The Lord of the Rings", price: "$—", change: "—", direction: "up", tag: "Awaiting feed" },
  { name: "Smothering Tithe", set: "Ravnica Remastered", price: "$—", change: "—", direction: "down", tag: "Awaiting feed" },
  { name: "Ancient Tomb", set: "Tempest", price: "$—", change: "—", direction: "up", tag: "Awaiting feed" },
  { name: "Esper Sentinel", set: "Modern Horizons 2", price: "$—", change: "—", direction: "down", tag: "Awaiting feed" },
];

export default function Home() {
  return (
    <main className="shell">
      <header className="topbar">
        <div className="brand"><span className="mark">V</span><span>VECTRA</span></div>
        <nav className="nav"><span>Overview</span><span>Markets</span><span>Research</span><span>Forecasts</span><span>Watchlist</span></nav>
        <span className="status">Foundation build</span>
      </header>

      <section className="hero">
        <div>
          <div className="eyebrow">Collectibles intelligence / MTG</div>
          <h1>See the move. Understand the why.</h1>
          <p className="sub">A clearer view of the Magic market — connecting price movement, catalysts, research, and forecast outcomes in one place.</p>
        </div>
      </section>

      <section className="grid" aria-label="Market overview">
        <article className="panel"><div className="metric-label">Tracked cards</div><div className="metric">—</div><div className="metric-note">Connect a catalog and market feed</div></article>
        <article className="panel"><div className="metric-label">Market movers · 24h</div><div className="metric">—</div><div className="metric-note">No live price source connected</div></article>
        <article className="panel"><div className="metric-label">Catalysts identified</div><div className="metric">—</div><div className="metric-note">Evidence-backed research queue</div></article>
        <article className="panel"><div className="metric-label">Forecast accuracy</div><div className="metric">—</div><div className="metric-note">Will populate after outcomes mature</div></article>
      </section>

      <div className="section-head"><h2>Market activity</h2><span className="small">Sample layout · not live data</span></div>
      <section className="content-grid">
        <article className="panel">
          <div className="section-head" style={{ marginTop: 0 }}><h2>Cards to investigate</h2><span className="pill">MTG</span></div>
          <table className="table">
            <thead><tr><th>Card</th><th>Market price</th><th>24h move</th><th>Data status</th></tr></thead>
            <tbody>{movers.map((card) => <tr key={card.name}><td><strong>{card.name}</strong><div className="small">{card.set}</div></td><td>{card.price}</td><td className={card.direction}> {card.change}</td><td><span className="pill">{card.tag}</span></td></tr>)}</tbody>
          </table>
          <div className="notice">Prices and percentage changes are intentionally blank. Vectra has not connected to a market-data provider yet; this screen is a product foundation, not a live market report.</div>
        </article>
        <article className="panel">
          <div className="section-head" style={{ marginTop: 0 }}><h2>Research desk</h2><span className="small">Evidence first</span></div>
          <div className="feed-item"><div className="feed-title">Catalyst timeline</div><div className="feed-desc">Connect announcements, set releases, tournament results, and other dated events to market observations.</div></div>
          <div className="feed-item"><div className="feed-title">Source confidence</div><div className="feed-desc">Keep confirmed facts separate from attributed claims, analyst interpretation, and unverified signals.</div></div>
          <div className="feed-item"><div className="feed-title">Forecast ledger</div><div className="feed-desc">Record the prediction, horizon, confidence, model version, and information cutoff — then score the result.</div></div>
          <div className="feed-item"><div className="feed-title">Watchlist alerts</div><div className="feed-desc">Prioritize cards by movement, liquidity context, and catalyst relevance.</div></div>
        </article>
      </section>
      <footer className="notice">Vectra is a research and market-intelligence tool. It does not execute trades. Forecasts are uncertain and must be evaluated against recorded outcomes.</footer>
    </main>
  );
}
