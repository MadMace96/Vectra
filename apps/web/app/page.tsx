"use client";

import { useEffect, useMemo, useState } from "react";

type Printing = {
  id?: string;
  set_name?: string;
  prices?: { usd?: string | null; usd_foil?: string | null; usd_etched?: string | null };
  image_uris?: { normal?: string };
  card_faces?: { image_uris?: { normal?: string } }[];
};
type OwnedCard = { name: string; quantity: number; printing?: Printing };
type Deck = { id: string; name: string; format?: string; commander?: string; cardNames?: string[]; cards?: OwnedCard[] };
type MarketSignal = { name: string; status: string; signal?: string; latest_price?: number; projected_price?: number; projected_change_pct?: number; change_7d_pct?: number | null; change_30d_pct?: number | null; confidence_pct?: number; observations?: number; drivers?: string[]; news_catalyst_score?: number; price_only_projected_change_pct?: number; news_catalysts?: { title: string; url: string; label: string; impact_points: number }[] };
type ResearchArticle = { title: string; url: string; source: string; published_at?: string | null; summary: string; category: string; matched_cards: string[]; match_type: string; catalyst_label: string };
type ModelEvaluation = { status: string; evaluated_forecasts: number; directional_accuracy_pct: number | null; mean_absolute_error_pct: number | null; printings_with_backtest: number };
type CatalystEvaluation = { status: string; events_checked: number; events_with_matches: number; summary: Record<string, { samples: number; average_change_pct: number | null; positive_share_pct: number | null }> };

const COLLECTION_KEY = "vectra-collection";
const DECKS_KEY = "vectra-decks";
const marketPrice = (card: OwnedCard) => card.printing?.prices?.usd ?? card.printing?.prices?.usd_foil ?? card.printing?.prices?.usd_etched ?? null;
const cardImage = (card: OwnedCard) => card.printing?.image_uris?.normal || card.printing?.card_faces?.[0]?.image_uris?.normal || "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(card.name) + "&format=image&version=normal";
const money = (value: number) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(value);

function CardImage({ card }: { card: OwnedCard }) {
  return <img className="dashboard-card-art" src={cardImage(card)} alt={card.name} loading="lazy" />;
}

export default function Home() {
  const [cards, setCards] = useState<OwnedCard[]>([]);
  const [decks, setDecks] = useState<Deck[]>([]);
  const [ready, setReady] = useState(false);
  const [selected, setSelected] = useState<OwnedCard | null>(null);
  const [signals, setSignals] = useState<MarketSignal[]>([]);
  const [signalsStatus, setSignalsStatus] = useState("Loading tracked market signals…");
  const [research, setResearch] = useState<ResearchArticle[]>([]);
  const [researchStatus, setResearchStatus] = useState("Loading MTG research…");
  const [evaluation, setEvaluation] = useState<ModelEvaluation | null>(null);
  const [catalystEvaluation, setCatalystEvaluation] = useState<CatalystEvaluation | null>(null);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(COLLECTION_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      if (Array.isArray(parsed)) setCards(parsed.filter((card: any) => card && typeof card.name === "string").map((card: any) => ({
        name: card.name,
        quantity: Number(card.quantity) > 0 ? Number(card.quantity) : 1,
        printing: card.printing && typeof card.printing === "object" ? card.printing : undefined,
      })));
    } catch { /* Keep the dashboard usable if browser storage is malformed. */ }
    try {
      const raw = localStorage.getItem(DECKS_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      if (Array.isArray(parsed)) setDecks(parsed.filter((deck: any) => deck && typeof deck.id === "string" && typeof deck.name === "string"));
    } catch { /* Deck library has its own recovery path. */ }
    setReady(true);
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/market/signals?limit=12&days=90", { cache: "no-store" })
      .then(async (response) => {
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Market signals are unavailable.");
        return result;
      })
      .then((result) => {
        if (cancelled) return;
        const rows = Array.isArray(result.signals) ? result.signals as MarketSignal[] : [];
        setSignals(rows.filter((item) => item.status === "forecast"));
        setSignalsStatus(rows.length
          ? rows.filter((item) => item.status === "forecast").length + " forecast-ready · " + (result.insufficient_data || 0) + " need more history"
          : "Import a collection to begin tracking printings.");
      })
      .catch((error) => {
        if (!cancelled) setSignalsStatus(error instanceof Error ? error.message : "Market analysis unavailable.");
      });
    fetch("/api/market/evaluation?days=365&limit=200", { cache: "no-store" }).then(async (response) => { const result = await response.json(); if (!response.ok) throw new Error(result.detail || "Model evaluation is unavailable."); return result; }).then((result) => { if (!cancelled) setEvaluation(result as ModelEvaluation); }).catch(() => { if (!cancelled) setEvaluation({ status: "collecting_history", evaluated_forecasts: 0, directional_accuracy_pct: null, mean_absolute_error_pct: null, printings_with_backtest: 0 }); });
    fetch("/api/market/catalysts/evaluation?limit=500", { cache: "no-store" }).then(async (response) => { const result = await response.json(); if (!response.ok) throw new Error(result.error || "Catalyst evaluation is unavailable."); return result; }).then((result) => { if (!cancelled) setCatalystEvaluation(result as CatalystEvaluation); }).catch(() => { if (!cancelled) setCatalystEvaluation({ status: "collecting_outcomes", events_checked: 0, events_with_matches: 0, summary: {} }); });
    fetch("/api/market/research?limit=8", { cache: "no-store" })
      .then(async (response) => {
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || result.error || "Market research is unavailable.");
        return result;
      })
      .then((result) => {
        if (cancelled) return;
        const articles = Array.isArray(result.articles) ? result.articles as ResearchArticle[] : [];
        setResearch(articles);
        setResearchStatus(articles.length ? articles.length + " recent articles · exact-name collection matching" : (result.feed_errors || []).join(" · ") || "No recent research articles were returned.");
      })
      .catch((error) => {
        if (!cancelled) setResearchStatus(error instanceof Error ? error.message : "Research feed unavailable.");
      });
    return () => { cancelled = true; };
  }, []);

  const stats = useMemo(() => {
    const copies = cards.reduce((sum, card) => sum + card.quantity, 0);
    const priced = cards.filter((card) => marketPrice(card) != null);
    const value = cards.reduce((sum, card) => sum + Number(marketPrice(card) || 0) * card.quantity, 0);
    return { copies, unique: cards.length, priced: priced.length, unpriced: cards.length - priced.length, value };
  }, [cards]);

  const featured = useMemo(() => [...cards]
    .filter((card) => marketPrice(card) != null)
    .sort((a, b) => Number(marketPrice(b) || 0) - Number(marketPrice(a) || 0))
    .slice(0, 6), [cards]);

  const recentDecks = decks.slice(0, 3);

  return (
    <main className="shell dashboard-shell">
      <header className="topbar">
        <a className="brand" href="/"><img className="brand-mark" src="/merx-mark.svg" alt="" /><span>MERX</span></a>
        <nav className="nav"><a href="/" aria-current="page">Dashboard</a><a href="/collection">My collection</a><a href="/decks">My decks</a></nav>
        <span className="status">{ready ? "MTG intelligence" : "Loading…"}</span>
      </header>

      <section className="dashboard-hero">
        <div>
          <div className="eyebrow">Collectibles intelligence / Magic: The Gathering</div>
          <h1>Know what you own.<br /><span>See what moves next.</span></h1>
          <p className="sub">Your collection, deck workspaces, and market signals in one focused command center.</p>
          <div className="dashboard-actions"><a className="primary-button" href="/collection">{cards.length ? "Open collection" : "Import your collection"} <span aria-hidden="true">→</span></a><a className="secondary-button" href="/decks">Explore decks</a></div>
        </div>
        <div className="dashboard-orbit" aria-hidden="true"><div className="orbit-ring orbit-one"/><div className="orbit-ring orbit-two"/><div className="orbit-core">V</div><span className="orbit-dot dot-one"/><span className="orbit-dot dot-two"/></div>
      </section>

      <section className="dashboard-stat-grid" aria-label="Collection overview">
        <article className="dashboard-stat"><span>Collection value</span><strong>{ready ? money(stats.value) : "—"}</strong><small>Based on available TCGplayer-reported quotes</small></article>
        <article className="dashboard-stat"><span>Total copies</span><strong>{ready ? stats.copies.toLocaleString() : "—"}</strong><small>{stats.unique.toLocaleString()} unique card names</small></article>
        <article className="dashboard-stat"><span>Price coverage</span><strong>{ready && stats.unique ? Math.round(stats.priced / stats.unique * 100) + "%" : "—"}</strong><small>{ready ? stats.priced + " priced · " + stats.unpriced + " without a quote" : "Loading collection"}</small></article>
        <article className="dashboard-stat"><span>Your decks</span><strong>{ready ? decks.length : "—"}</strong><small><a href="/decks">Open deck library →</a></small></article>
      </section>

      <section className="dashboard-section-head"><div><div className="eyebrow">Portfolio snapshot</div><h2>Cards in your collection</h2><p className="small">Your highest-priced owned cards with an available market quote.</p></div><a className="text-link" href="/collection">View all cards →</a></section>
      {!ready ? <div className="dashboard-empty">Loading your collection…</div> : featured.length ? (
        <section className="dashboard-owned-grid">
          {featured.map((card) => <button type="button" className="dashboard-owned-card" key={card.name} onClick={() => setSelected(card)}>
            <CardImage card={card}/>
            <span className="dashboard-owned-info"><strong>{card.name}</strong><small>{card.printing?.set_name || "Printing not selected"} · ×{card.quantity}</small><b>{money(Number(marketPrice(card)))}</b></span>
          </button>)}
        </section>
      ) : <div className="dashboard-empty"><div className="empty-icon">V</div><h3>Your market view starts with your cards</h3><p>Import a Moxfield collection or decklist to see your own cards, prices, and collection coverage here.</p><a className="primary-button" href="/collection">Set up collection →</a></div>}

      <section className="dashboard-lower-grid">
        <article className="panel dashboard-intel-panel">
          <div className="eyebrow">MERX Optima / 30-day outlook</div><h2>Market signals</h2>
          <p className="sub">Momentum-based estimates from your tracked printings. Signals require at least seven daily observations; confidence is a data-quality score, not a probability of profit.</p>
          <div className="intel-status-list">
            <div><span className="intel-indicator active"/> <span><b>Price history</b><small>Daily TCGplayer Market Price via Scryfall / TCGCSV</small></span><em>Connected</em></div>
            <div><span className="intel-indicator active"/> <span><b>Trend model</b><small>7/30-day momentum, agreement and volatility</small></span><em>Beta</em></div>
            <div><span className="intel-indicator"/> <span><b>Price-model backtest</b><small>{evaluation?.evaluated_forecasts ? evaluation.evaluated_forecasts + " walk-forward 30-day forecasts across " + evaluation.printings_with_backtest + " printings" : "Collecting enough daily history to test past forecasts"}</small></span><em>{evaluation?.directional_accuracy_pct != null ? evaluation.directional_accuracy_pct + "% direction" : "Pending"}</em></div>
            <div><span className="intel-indicator"/> <span><b>News catalyst validation</b><small>{catalystEvaluation?.events_with_matches ? catalystEvaluation.events_with_matches + " matched archived events · 7-day sample " + (catalystEvaluation.summary["7"]?.samples || 0) : "Collecting prospective news and post-event price observations"}</small></span><em>{catalystEvaluation?.summary["7"]?.average_change_pct != null ? (catalystEvaluation.summary["7"].average_change_pct > 0 ? "+" : "") + catalystEvaluation.summary["7"].average_change_pct + "% avg" : "Building data"}</em></div>
          </div>
          <div className="market-signal-list">
            {signals.length ? signals.slice(0, 5).map((signal) => <div className="market-signal-row" key={signal.name}>
              <span><b>{signal.name}</b><small>{signal.signal === "upside_watch" ? "Upside watch" : signal.signal === "downside_watch" ? "Downside watch" : "Neutral"} · {signal.observations || 0} observations</small>{signal.news_catalysts?.length ? signal.news_catalysts.slice(0, 2).map((catalyst) => <small className="signal-catalyst" key={catalyst.url}>{catalyst.label}: <a href={catalyst.url} target="_blank" rel="noreferrer">{catalyst.title} ↗</a> ({catalyst.impact_points > 0 ? "+" : ""}{catalyst.impact_points.toFixed(1)} pts)</small>) : research.find((article) => article.matched_cards.some((name) => name.toLowerCase() === signal.name.toLowerCase())) ? <small className="signal-catalyst">Related coverage: <a href={research.find((article) => article.matched_cards.some((name) => name.toLowerCase() === signal.name.toLowerCase()))!.url} target="_blank" rel="noreferrer">{research.find((article) => article.matched_cards.some((name) => name.toLowerCase() === signal.name.toLowerCase()))!.title} ↗</a></small> : null}</span>
              <span className={"market-signal-value " + (signal.signal === "downside_watch" ? "negative" : "")}><b>{signal.projected_change_pct! > 0 ? "+" : ""}{signal.projected_change_pct?.toFixed(1)}%</b><small>{money(signal.latest_price || 0)} → {money(signal.projected_price || 0)}</small><small>Data confidence: {signal.confidence_pct ?? "—"}%</small><small>Price trend {signal.price_only_projected_change_pct?.toFixed(1) ?? "—"}% + news {signal.news_catalyst_score?.toFixed(1) ?? "0.0"} pts</small></span>
            </div>) : <p className="helper-text">{signalsStatus}</p>}
          </div>
          <small className="helper-text">{signalsStatus}</small>
          <div className="research-feed">
            <div className="research-feed-heading"><div><div className="eyebrow">External coverage</div><h3>Research & catalysts</h3></div><small>{researchStatus}</small></div>
            {research.length ? research.slice(0, 6).map((article) => <article className="research-item" key={article.url}>
              <div className="research-item-meta"><span>{article.source}</span><span>{article.category.replaceAll("_", " ")}</span></div>
              <a href={article.url} target="_blank" rel="noreferrer"><b>{article.title}</b> ↗</a>
              <p>{article.summary}</p>
              {article.matched_cards.length ? <div className="research-card-matches"><span>Potential catalyst matches</span>{article.matched_cards.map((name) => <i key={name}>{name}</i>)}</div> : <small className="helper-text">No exact card-name match in your tracked collection.</small>}
            </article>) : <p className="helper-text">{researchStatus}</p>}
            <p className="helper-text">Article mentions are research leads, not proof that an event caused a price move.</p>
          </div>
        </article>
        <article className="panel dashboard-decks-panel">
          <div className="dashboard-section-head compact"><div><div className="eyebrow">Build & organize</div><h2>Your decks</h2></div><a className="text-link" href="/decks">All decks →</a></div>
          {ready && recentDecks.length ? <div className="dashboard-deck-list">{recentDecks.map((deck) => {
            const coverName = deck.commander || deck.cards?.[0]?.name || deck.cardNames?.[0];
            const coverCard = coverName ? deck.cards?.find((card) => card.name === coverName) || { name: coverName, quantity: 1 } : null;
            const count = deck.cards?.reduce((sum, card) => sum + (Number(card.quantity) || 1), 0) || deck.cardNames?.length || 0;
            return <a className="dashboard-deck-row" href={"/decks/" + deck.id} key={deck.id}>{coverCard ? <CardImage card={coverCard}/> : <span className="dashboard-deck-placeholder">V</span>}<span><b>{deck.name}</b><small>{count} cards · {deck.format || "Commander"}</small></span><span aria-hidden="true">↗</span></a>;
          })}</div> : <div className="dashboard-empty compact-empty"><p>No decks yet. Create a deck workspace and keep its list separate from your collection.</p><a className="text-link" href="/decks">Create your first deck →</a></div>}
        </article>
      </section>

      <footer className="notice">MERX is a research and market-intelligence tool. Market prices are TCGplayer Market Price estimates supplied through Scryfall and TCGCSV daily snapshots, not guaranteed sale prices. MERX does not execute trades.</footer>

      {selected && <div className="modal-backdrop" onClick={() => setSelected(null)}><div className="card-modal dashboard-card-modal" onClick={(event) => event.stopPropagation()}><button className="modal-close" onClick={() => setSelected(null)} aria-label="Close card details">×</button><CardImage card={selected}/><div><div className="eyebrow">Owned card</div><h2>{selected.name}</h2><p className="sub">{selected.printing?.set_name || "Printing not selected"} · Quantity {selected.quantity}</p><strong className="dashboard-modal-price">{marketPrice(selected) != null ? money(Number(marketPrice(selected))) : "No quote available"}</strong><p className="helper-text">TCGplayer-reported market data supplied through Scryfall.</p><a className="scryfall-link" href={"https://scryfall.com/search?q=" + encodeURIComponent('!"' + selected.name + '"')} target="_blank" rel="noreferrer">View printings on Scryfall ↗</a></div></div></div>}
    </main>
  );
}
