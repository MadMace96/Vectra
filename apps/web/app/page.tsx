"use client";

import { useEffect, useMemo, useState } from "react";

type Printing = { id?: string; set_name?: string; prices?: { usd?: string | null; usd_foil?: string | null; usd_etched?: string | null } };
type OwnedCard = { name: string; quantity: number; printing?: Printing };
type MarketSignal = {
  name: string; status: string; signal?: string; printing_id?: string; set_code?: string;
  latest_price?: number; projected_price?: number; projected_change_pct?: number;
  change_7d_pct?: number | null; change_30d_pct?: number | null; confidence_pct?: number;
  observations?: number; history_days?: number; as_of?: string; drivers?: string[];
  news_catalyst_score?: number; price_only_projected_change_pct?: number;
  news_catalysts?: { title: string; url: string; label: string; impact_points: number; source?: string; historical_prior?: { samples: number; average_change_pct: number; positive_share_pct: number } | null }[];
};
type ResearchArticle = { title: string; url: string; source: string; published_at?: string | null; summary: string; category: string; matched_cards: string[]; match_type: string; catalyst_label: string };
type ModelEvaluation = { status: string; evaluated_forecasts: number; directional_accuracy_pct: number | null; mean_absolute_error_pct: number | null; printings_with_backtest: number };
type CatalystEvaluation = { status: string; events_checked: number; events_with_matches: number; summary: Record<string, { samples: number; average_change_pct: number | null; positive_share_pct: number | null }> };

const COLLECTION_KEY = "vectra-collection";
const money = (value?: number | null) => value == null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(value);
const cardArt = (signal: MarketSignal) => signal.printing_id
  ? "https://api.scryfall.com/cards/" + encodeURIComponent(signal.printing_id) + "?format=image&version=normal"
  : "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(signal.name) + "&format=image&version=normal";

function OpportunityCard({ signal, owned }: { signal: MarketSignal; owned: boolean }) {
  const actualUp = (signal.change_7d_pct ?? 0) >= 15;
  const actualDown = (signal.change_7d_pct ?? 0) <= -15;
  const up = actualUp || signal.signal === "upside_watch";
  const down = actualDown || signal.signal === "downside_watch";
  const movement = signal.projected_change_pct ?? 0;
  return <article className="opportunity-card">
    <div className="opportunity-art-wrap"><img className="opportunity-art" src={cardArt(signal)} alt={signal.name + " card art"} loading="lazy"/>
      <span className={"opportunity-direction " + (up ? "up" : down ? "down" : "flat")}>{actualUp ? "Already spiking" : actualDown ? "Already dropping" : up ? "Potential spike" : down ? "Potential drop" : "Watch"}</span>
    </div>
    <div className="opportunity-content">
      <div className="opportunity-card-heading"><div><h3>{signal.name}</h3><small>{(signal.set_code || "Printing") .toUpperCase()} · {signal.observations || 0} price observations</small></div><span className={"opportunity-change " + (movement >= 0 ? "positive" : "negative")}>{movement > 0 ? "+" : ""}{movement.toFixed(1)}%</span></div>
      <div className="opportunity-prices"><span><small>Market now</small><b>{money(signal.latest_price)}</b></span><span><small>30-day model</small><b>{money(signal.projected_price)}</b></span><span><small>7-day move</small><b>{signal.change_7d_pct == null ? "—" : (signal.change_7d_pct > 0 ? "+" : "") + signal.change_7d_pct.toFixed(1) + "%"}</b></span></div>
      <div className="opportunity-reasons"><b>Why MERX is watching</b>
        {actualUp || actualDown ? <p>• Real market move: {signal.change_7d_pct! > 0 ? "+" : ""}{signal.change_7d_pct!.toFixed(1)}% over the last 7 days.</p> : null}
        {(signal.drivers?.length ? signal.drivers : ["Price history is accumulating; no validated directional driver yet."]).map((reason, index) => <p key={index}>• {reason}</p>)}
        {signal.news_catalysts?.slice(0, 3).map((item) => <p className="opportunity-catalyst" key={item.url}>• {item.label}: <a href={item.url} target="_blank" rel="noreferrer">{item.title} ↗</a>{item.historical_prior ? " · Prior " + item.historical_prior.samples + "-sample 7-day category outcome: " + (item.historical_prior.average_change_pct > 0 ? "+" : "") + item.historical_prior.average_change_pct.toFixed(1) + "% average" : ""}</p>)}
      </div>
      <div className="opportunity-footer"><span>{owned ? "In your collection" : "Not in your collection"}</span><span>Data confidence: {signal.confidence_pct ?? "—"}% · As of {signal.as_of || "—"}</span></div>
    </div>
  </article>;
}

export default function Home() {
  const [ownedNames, setOwnedNames] = useState<Set<string>>(new Set());
  const [signals, setSignals] = useState<MarketSignal[]>([]);
  const [signalsStatus, setSignalsStatus] = useState("Loading market opportunities…");
  const [research, setResearch] = useState<ResearchArticle[]>([]);
  const [researchStatus, setResearchStatus] = useState("Loading market research…");
  const [evaluation, setEvaluation] = useState<ModelEvaluation | null>(null);
  const [catalystEvaluation, setCatalystEvaluation] = useState<CatalystEvaluation | null>(null);
  const [filter, setFilter] = useState<"all" | "spikes" | "drops">("all");

  useEffect(() => {
    try {
      const raw = localStorage.getItem(COLLECTION_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      if (Array.isArray(parsed)) setOwnedNames(new Set(parsed.filter((card: any) => card && typeof card.name === "string").map((card: any) => card.name.toLowerCase().trim())));
    } catch { /* Dashboard remains available if local storage is malformed. */ }
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/market/signals?limit=100&days=90", { cache: "no-store" })
      .then(async (response) => { const result = await response.json(); if (!response.ok) throw new Error(result.error || "Market signals are unavailable."); return result; })
      .then((result) => {
        if (cancelled) return;
        const rows = Array.isArray(result.signals) ? result.signals as MarketSignal[] : [];
        setSignals(rows.filter((item) => item.status === "forecast"));
        setSignalsStatus(rows.filter((item) => item.status === "forecast").length + " forecast-ready · " + (result.insufficient_data || 0) + " still building history");
        const articles = Array.isArray(result.research_articles) ? result.research_articles as ResearchArticle[] : [];
        setResearch(articles);
        setResearchStatus(result.research_status || "Research feed checked");
      })
      .catch((error) => { if (!cancelled) setSignalsStatus(error instanceof Error ? error.message : "Market analysis unavailable."); });
    fetch("/api/market/evaluation?days=365&limit=200", { cache: "no-store" }).then(async (response) => { const result = await response.json(); if (!response.ok) throw new Error("Evaluation unavailable"); return result; }).then((result) => { if (!cancelled) setEvaluation(result as ModelEvaluation); }).catch(() => {});
    fetch("/api/market/catalysts/evaluation?limit=500", { cache: "no-store" }).then(async (response) => { const result = await response.json(); if (!response.ok) throw new Error("Catalyst evaluation unavailable"); return result; }).then((result) => { if (!cancelled) setCatalystEvaluation(result as CatalystEvaluation); }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  const ranked = useMemo(() => [...signals].sort((a, b) => Math.abs(b.projected_change_pct || 0) - Math.abs(a.projected_change_pct || 0)), [signals]);
  const filtered = ranked.filter((item) => filter === "all" || (filter === "spikes" ? item.signal === "upside_watch" || (item.change_7d_pct ?? 0) >= 15 : item.signal === "downside_watch" || (item.change_7d_pct ?? 0) <= -15));
  const owned = filtered.filter((item) => ownedNames.has(item.name.toLowerCase().trim()));
  const watch = filtered.filter((item) => !ownedNames.has(item.name.toLowerCase().trim()));
  const spikes = ranked.filter((item) => item.signal === "upside_watch" || (item.change_7d_pct ?? 0) >= 15).length;
  const drops = ranked.filter((item) => item.signal === "downside_watch" || (item.change_7d_pct ?? 0) <= -15).length;

  return <main className="shell dashboard-shell">
    <header className="topbar">
      <a className="brand" href="/"><img className="brand-mark" src="/merx-mark.svg" alt=""/><span>MERX</span></a>
      <nav className="nav"><a href="/" aria-current="page">Dashboard</a><a href="/collection">My collection</a><a href="/decks">My decks</a></nav>
      <span className="status">Market intelligence</span>
    </header>

    <section className="dashboard-hero market-hero">
      <div><div className="eyebrow">MERX Optima / Market intelligence</div><h1>Find the move<br/><span>before the market.</span></h1>
        <p className="sub">Potential spikes, emerging drops, real market prices, and the evidence behind each signal. Your collection is used only to identify which opportunities you already own.</p>
        <div className="dashboard-actions"><a className="primary-button" href="/collection">Manage collection →</a><a className="secondary-button" href="/decks">Deck optimizer</a></div>
      </div>
      <div className="market-hero-stats"><div><b>{spikes}</b><span>Potential spikes</span></div><div><b>{drops}</b><span>Potential drops</span></div><div><b>{signals.length}</b><span>Cards with forecasts</span></div></div>
    </section>

    <section className="market-sync-status"><div><strong>Live market intelligence</strong><small>{signalsStatus}</small></div><div className="market-sync-metrics"><span>Price source: TCGplayer-reported market prices via Scryfall / TCGCSV</span><span>30-day outlook</span></div></section>

    <section className="market-opportunities">
      <div className="dashboard-section-head"><div><div className="eyebrow">Opportunity scanner</div><h2>Market movers & potential opportunities</h2><p className="small">Cards are ranked by the size of the modelled move. Select a filter to focus the feed.</p></div>
        <div className="opportunity-filters"><button className={filter === "all" ? "active" : ""} onClick={() => setFilter("all")}>All</button><button className={filter === "spikes" ? "active" : ""} onClick={() => setFilter("spikes")}>Potential spikes</button><button className={filter === "drops" ? "active" : ""} onClick={() => setFilter("drops")}>Potential drops</button></div>
      </div>
      {filtered.length ? <>
        <div className="opportunity-group"><div className="opportunity-group-heading"><h3>Your collection · actionable movers</h3><span>{owned.length} cards</span></div>{owned.length ? <div className="opportunity-grid">{owned.map((signal) => <OpportunityCard key={signal.printing_id || signal.name} signal={signal} owned/> )}</div> : <p className="dashboard-empty compact-empty">No cards in your collection currently meet the forecast criteria. This is not a negative rating; it means no sufficiently supported directional signal is available.</p>}</div>
        <div className="opportunity-group"><div className="opportunity-group-heading"><h3>Outside your collection · market watch</h3><span>{watch.length} cards</span></div>{watch.length ? <div className="opportunity-grid">{watch.map((signal) => <OpportunityCard key={signal.printing_id || signal.name} signal={signal} owned={false}/>)}</div> : <p className="dashboard-empty compact-empty">No additional cards in the currently tracked market dataset. The wider-market discovery scanner is the next expansion; MERX will not invent untracked prices or pretend this is the entire MTG market.</p>}</div>
      </> : <div className="dashboard-empty"><h3>No validated directional signals yet</h3><p>{signalsStatus}. MERX will show cards when there is enough price history to support a forecast rather than filling the dashboard with guesses.</p></div>}
    </section>

    <section className="dashboard-lower-grid market-lower-grid">
      <article className="panel dashboard-intel-panel"><div className="eyebrow">Model quality / transparency</div><h2>How reliable are the signals?</h2>
        <div className="intel-status-list">
          <div><span className="intel-indicator active"/><span><b>Price-model backtest</b><small>{evaluation?.evaluated_forecasts ? evaluation.evaluated_forecasts + " walk-forward 30-day forecasts across " + evaluation.printings_with_backtest + " printings" : "Collecting enough daily history to test prior forecasts"}</small></span><em>{evaluation?.directional_accuracy_pct != null ? evaluation.directional_accuracy_pct + "% directional accuracy" : "Pending"}</em></div>
          <div><span className="intel-indicator"/><span><b>News catalyst track record</b><small>{catalystEvaluation?.events_with_matches ? catalystEvaluation.events_with_matches + " matched archived events · " + (catalystEvaluation.summary["7"]?.samples || 0) + " seven-day outcomes" : "Building prospective event and price history"}</small></span><em>{catalystEvaluation?.summary["7"]?.average_change_pct != null ? (catalystEvaluation.summary["7"].average_change_pct > 0 ? "+" : "") + catalystEvaluation.summary["7"].average_change_pct + "% average" : "Not enough samples"}</em></div>
        </div>
        <p className="helper-text">Confidence is a data-quality score, not a probability of profit. Backtests are historical simulations; news correlations are observational, not proof of causation. No sales-volume or inventory feed is currently included.</p>
      </article>
      <article className="panel"><div className="eyebrow">Market context</div><h2>Research & catalysts</h2><p className="small">{researchStatus}</p>
        {research.length ? research.slice(0, 8).map((article) => <article className="research-item" key={article.url}><div className="research-item-meta"><span>{article.source}</span><span>{article.category.replaceAll("_", " ")}</span></div><a href={article.url} target="_blank" rel="noreferrer"><b>{article.title}</b> ↗</a><p>{article.summary}</p>{article.matched_cards.length ? <div className="research-card-matches"><span>Matched cards in your tracked collection</span>{article.matched_cards.map((name) => <i key={name}>{name}</i>)}</div> : null}</article>) : <p className="helper-text">{researchStatus}</p>}
      </article>
    </section>

    <footer className="notice">Market prices are TCGplayer Market Price estimates supplied through Scryfall and TCGCSV daily snapshots, not guaranteed sale prices. Forecasts are estimates, not guarantees or financial advice. MERX does not execute trades.</footer>
  </main>;
}
