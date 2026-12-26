"use client";

import { useEffect, useState } from "react";

type Speculation = {
  name: string;
  status?: string;
  research_score?: number;
  quality_flags?: string[];
  catalyst?: string;
  price_metric?: string | null;
  is_provisional?: boolean;
  printing_id?: string;
  set_code?: string;
  price_finish?: string | null;
  latest_price?: number | null;
  projected_price?: number | null;
  projected_change_pct?: number | null;
  confidence_pct?: number | null;
  cultural_attention_score?: number | null;
  cultural_evidence_status?: string;
  cultural_evidence_count_30d?: number;
  cultural_source_count_30d?: number;
  cultural_acceleration_pct?: number | null;
  cultural_mentions_7d?: number;
  adoption_evidence_status?: string;
  adoption_snapshot_count?: number;
  adoption_deck_count?: number | null;
  adoption_sampled_decks?: number | null;
  adoption_sampled_commander_count?: number | null;
  adoption_inclusion_pct?: number | null;
  adoption_change_7d_pct?: number | null;
  adoption_change_30d_pct?: number | null;
  adoption_change_30d_pp?: number | null;
  prediction_engine?: {
    engine_status?: string;
    range_low_price?: number | null;
    range_high_price?: number | null;
    training_samples?: number;
    probability_calibrated?: boolean;
  };
  change_7d_pct?: number | null;
  change_30d_pct?: number | null;
  opportunity_direction?: "upside" | "downside" | "watch";
  impact_score?: number;
  drivers?: string[];
  news_catalysts?: { title: string; url: string; label: string }[];
  as_of?: string;
  commander_synergy?: {
    score?: number;
    confidence?: string;
    commander?: { name?: string };
    evidence?: { evidence?: { explanation?: string }[]; reason?: string };
    note?: string;
  };
};

const money = (value?: number | null) => value == null
  ? "—"
  : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 }).format(value);

const cardArt = (card: Speculation) => card.printing_id
  ? "https://api.scryfall.com/cards/" + encodeURIComponent(card.printing_id) + "?format=image&version=small"
  : "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(card.name) + "&format=image&version=small";

function SpeculationRow({ card, direction, index }: { card: Speculation; direction: "upside" | "downside"; index: number }) {
  const change = card.projected_change_pct;
  const thesis = card.drivers?.[0] || card.news_catalysts?.[0]?.label;
  return <article className="spec-row">
    <img className="spec-thumb" src={cardArt(card)} alt={card.name + " card"} loading="lazy"/>
    <div className="spec-row-main">
      <div className="spec-row-top">
        <span className="spec-rank">{index + 1}.</span>
        <b className="spec-name">{card.name}</b>
        <strong className={"spec-change " + (direction === "upside" ? "spec-positive" : "spec-negative")}>
          {change == null ? "—" : (change > 0 ? "+" : "") + change.toFixed(1) + "%"}
        </strong>
      </div>
      <div className="spec-meta">{(card.set_code || "Unknown set").toUpperCase()} · {card.price_finish || "market"} · {card.status === "research" ? "Research lead · score " + (card.research_score ?? "—") : card.confidence_pct == null ? "Confidence building" : Math.round(card.confidence_pct) + "% model confidence"}</div>
      <div className="spec-prices">
        <span>Now <b>{money(card.latest_price)}</b></span>
        <span>30d estimate <b>{card.status === "research" ? "Not forecast yet" : money(card.projected_price)}</b></span>
        {card.status !== "research" && card.prediction_engine?.engine_status === "active" ? <span>30d range <b>{money(card.prediction_engine.range_low_price)}–{money(card.prediction_engine.range_high_price)}</b></span> : null}
      </div>
      <details className="spec-thesis">
        <summary>Why it's on the list</summary>
        {card.status === "research" ? <p>{card.catalyst || thesis || "Source-backed market evidence has surfaced this printing for review."}</p> : thesis ? <p>{thesis}</p> : <p>The model identified a {direction === "upside" ? "positive" : "negative"} price setup from available market history. A stronger catalyst explanation is not yet available.</p>}
        {card.status === "research" ? <p>Research lead only. {card.price_metric ? "Price metric: " + card.price_metric + "." : "A comparable current price has not yet been verified."} {card.quality_flags?.length ? "Quality checks: " + card.quality_flags.join(", ") + "." : ""}</p> : null}
        {card.news_catalysts?.[0] ? <a href={card.news_catalysts[0].url} target="_blank" rel="noreferrer">{card.news_catalysts[0].title} ↗</a> : null}
        <p>7-day move: {card.change_7d_pct == null ? "—" : (card.change_7d_pct > 0 ? "+" : "") + card.change_7d_pct.toFixed(1) + "%"} · 30-day move: {card.change_30d_pct == null ? "—" : (card.change_30d_pct > 0 ? "+" : "") + card.change_30d_pct.toFixed(1) + "%"}</p>
        {card.cultural_attention_score != null ? <p>Community attention: {card.cultural_attention_score.toFixed(0)}/100 ({card.cultural_evidence_status || "limited"}; {card.cultural_source_count_30d || 0} sources, {card.cultural_evidence_count_30d || 0} observations in 30d). {card.cultural_acceleration_pct == null ? "Acceleration unavailable." : "7-day mention-rate acceleration: " + (card.cultural_acceleration_pct > 0 ? "+" : "") + card.cultural_acceleration_pct.toFixed(0) + "%."}</p> : <p>Community demand evidence: not yet available.</p>}
        {card.adoption_evidence_status && card.adoption_evidence_status !== "unavailable" ? <p>EDHREC sampled top-list inclusion: {card.adoption_inclusion_pct == null ? "—" : card.adoption_inclusion_pct.toFixed(2) + "%"} across {card.adoption_sampled_commander_count ?? "—"} commander pages and {card.adoption_sampled_decks ?? "—"} sampled decks. {card.adoption_change_7d_pct == null ? "Trend is still building." : "7-day change: " + (card.adoption_change_7d_pct > 0 ? "+" : "") + card.adoption_change_7d_pct.toFixed(1) + "%."} {card.adoption_change_30d_pct == null ? "" : "30-day change: " + (card.adoption_change_30d_pct > 0 ? "+" : "") + card.adoption_change_30d_pct.toFixed(1) + "% (" + (card.adoption_change_30d_pp! > 0 ? "+" : "") + card.adoption_change_30d_pp!.toFixed(2) + " percentage points)."} This is sampled top-list coverage, not total EDHREC adoption.</p> : <p>EDHREC adoption history: awaiting its first snapshots.</p>}
      </details>
    </div>
  </article>;
}




function CommanderSynergyRow({ card, index }: { card: Speculation; index: number }) {
  const synergy = card.commander_synergy;
  const commanderName = synergy?.commander?.name || "New Commander";
  const reasons = synergy?.evidence?.evidence?.map((item) => item.explanation).filter(Boolean) || [];
  return <article className="spec-row">
    <img className="spec-thumb" src={cardArt(card)} alt={card.name + " card"} loading="lazy"/>
    <div className="spec-row-main">
      <div className="spec-row-top">
        <span className="spec-rank">{index + 1}.</span>
        <b className="spec-name">{card.name}</b>
        <strong className="spec-change">{synergy?.score ?? "—"}/100</strong>
      </div>
      <div className="spec-meta">Commander catalyst: {commanderName} · mechanical discovery rank, not probability</div>
      <div className="spec-prices">
        <span>Now <b>{money(card.latest_price)}</b></span>
        <span>7d <b>{card.change_7d_pct == null ? "—" : (card.change_7d_pct > 0 ? "+" : "") + card.change_7d_pct.toFixed(1) + "%"}</b></span>
        <span>30d <b>{card.change_30d_pct == null ? "—" : (card.change_30d_pct > 0 ? "+" : "") + card.change_30d_pct.toFixed(1) + "%"}</b></span>
      </div>
      <details className="spec-thesis">
        <summary>Why this Commander makes it interesting</summary>
        {reasons.length ? <ul>{reasons.map((reason, i) => <li key={i}>{reason}</li>)}</ul> : <p>{synergy?.evidence?.reason || "The mechanical heuristic found a possible interaction."}</p>}
        <p>{synergy?.note || "Mechanical discovery is an early research signal, not proof of deck adoption, liquidity, or future price appreciation."}</p>
      </details>
    </div>
  </article>;
}

export default function Home() {
  const [upside, setUpside] = useState<Speculation[]>([]);
  const [downside, setDownside] = useState<Speculation[]>([]);
  const [commanderSynergy, setCommanderSynergy] = useState<Speculation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetch("/api/market/signals?limit=15&days=90", { cache: "no-store" })
      .then(async (response) => {
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Market speculation data is unavailable.");
        return result;
      })
      .then((result) => {
        if (cancelled) return;
        const groups = result.opportunity_groups && typeof result.opportunity_groups === "object" ? result.opportunity_groups : {};
        const all = Array.isArray(result.signals) ? result.signals as Speculation[] : [];
        const up = Array.isArray(groups.upside) ? groups.upside as Speculation[] : all.filter((item) => item.opportunity_direction === "upside");
        const down = Array.isArray(groups.downside) ? groups.downside as Speculation[] : all.filter((item) => item.opportunity_direction === "downside");
        const research = Array.isArray(result.research_candidates) ? result.research_candidates as Speculation[] : [];
        const mergeLane = (forecastRows: Speculation[], direction: "upside" | "downside") => {
          const rows = [...forecastRows.filter((item) => item.status === "forecast"), ...research.filter((item) => item.opportunity_direction === direction && item.status === "research")];
          const seen = new Set<string>();
          return rows.filter((item) => {
            const key = item.printing_id || item.name;
            if (seen.has(key)) return false;
            seen.add(key);
            return true;
          }).slice(0, 15);
        };
        setUpside(mergeLane(up, "upside"));
        setDownside(mergeLane(down, "downside"));
        setCommanderSynergy(Array.isArray(groups.commander_synergy) ? groups.commander_synergy as Speculation[] : []);
        setLoading(false);
      })
      .catch((reason) => {
        if (cancelled) return;
        setError(reason instanceof Error ? reason.message : "Market speculation data is unavailable.");
        setLoading(false);
      });
    return () => { cancelled = true; };
  }, []);

  return <main className="shell dashboard-shell spec-dashboard">
    <header className="topbar">
      <a className="brand" href="/"><img className="brand-mark" src="/vectra-mark.svg" alt=""/><span>VECTRA OPTIMA</span></a>
      <nav className="nav" aria-label="Main navigation">
        <a href="/" aria-current="page">Spec dashboard</a>
        <a href="/play-signals">Play signals</a>
        <a href="/collection">My collection</a>
        <a href="/decks">My decks</a>
        <a href="/portfolio">Portfolio</a>
      </nav>
      <span className="status">30-day market outlook</span>
    </header>

    <section className="spec-dashboard-heading">
      <div>
        <div className="eyebrow">Vectra market intelligence</div>
        <h1>Speculation dashboard</h1>
        <p>Up to 15 candidates in each direction. Forecasts and early research leads are labeled separately; neither is a confirmed mover or guaranteed outcome.</p>
      </div>
      <div className="spec-dashboard-counts">
        <div><b>{upside.length}/15</b><span>Positive outlooks</span></div>
        <div><b>{downside.length}/15</b><span>Negative outlooks</span></div>
      </div>
    </section>

    {error ? <div className="spec-state spec-error">{error}</div> : null}
    {loading ? <div className="spec-state">Loading the latest market speculation…</div> : null}

    <section className="spec-board" aria-label="Market speculation rankings">
      <section className="spec-panel">
        <header className="spec-panel-heading">
          <div><span className="spec-heading-mark spec-positive-bg">↗</span><div><h2>Potential to rise</h2><p>Forecasts first, then emerging research leads</p></div></div>
          <b>{upside.length}/15</b>
        </header>
        {upside.length ? <div className="spec-list">{upside.map((card, index) => <SpeculationRow key={card.printing_id || card.name} card={card} direction="upside" index={index}/>)}</div> : <div className="spec-empty">{loading ? "Collecting forecasts…" : "No positive forecasts currently meet the model's criteria. Vectra won't pad the list with weak candidates."}</div>}
      </section>

      <section className="spec-panel">
        <header className="spec-panel-heading">
          <div><span className="spec-heading-mark spec-negative-bg">↘</span><div><h2>Potential to fall</h2><p>Forecasts first, then emerging research leads</p></div></div>
          <b>{downside.length}/15</b>
        </header>
        {downside.length ? <div className="spec-list">{downside.map((card, index) => <SpeculationRow key={card.printing_id || card.name} card={card} direction="downside" index={index}/>)}</div> : <div className="spec-empty">{loading ? "Collecting forecasts…" : "No negative forecasts currently meet the model's criteria. Vectra won't pad the list with weak candidates."}</div>}
      </section>
    </section>

    <section className="spec-panel commander-synergy-panel" aria-label="Commander synergy discoveries">
      <header className="spec-panel-heading">
        <div><span className="spec-heading-mark">✦</span><div><h2>Commander synergy discoveries</h2><p>Older, accessible cards with newly relevant mechanical relationships</p></div></div>
        <b>{commanderSynergy.length}/15</b>
      </header>
      <p className="spec-meta">These are early discovery leads, not price forecasts. Vectra checks Commander color identity and explains the mechanical relationship; deck adoption and supply still need independent confirmation.</p>
      {commanderSynergy.length ? <div className="spec-list">{commanderSynergy.map((card, index) => <CommanderSynergyRow key={card.printing_id || card.name} card={card} index={index}/>)}</div> : <div className="spec-empty">{loading ? "Checking new Commanders against older cards…" : "No older-card Commander synergies currently meet the discovery threshold in this analysis window."}</div>}
    </section>

    <footer className="notice">Forecasts are speculative estimates based on available market data. They are not financial advice, guaranteed prices, or confirmed buy/sell signals.</footer>
  </main>;
}
