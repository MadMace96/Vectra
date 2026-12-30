"use client";

import { useEffect, useState } from "react";
import SiteNav from "./site-nav";

type Speculation = {
  name: string;
  status?: string;
  research_score?: number;
  quality_flags?: string[];
  catalyst?: string;
  price_metric?: string | null;
  is_provisional?: boolean;
  printing_id?: string;
  printing_variant_id?: string;
  set_code?: string;
  price_finish?: string | null;
  latest_price?: number | null;
  projected_price?: number | null;
  projected_change_pct?: number | null;
  confidence_pct?: number | null;
  change_7d_pct?: number | null;
  change_30d_pct?: number | null;
  cross_printing_lag_score?: number | null;
  cross_printing_base_price?: number | null;
  cross_printing_base_change_7d_pct?: number | null;
  cross_printing_premium_change_7d_pct?: number | null;
  cross_printing_lag_reason?: string;
  printing_comparison_status?: string;
  opportunity_direction?: "upside" | "downside" | "watch";
  impact_score?: number;
  drivers?: string[];
  news_catalysts?: { title: string; url: string; label: string }[];
  as_of?: string;
};

const money = (value?: number | null) => value == null
  ? "—"
  : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 }).format(value);

const cardArt = (card: Speculation) => card.printing_id
  ? "https://api.scryfall.com/cards/" + encodeURIComponent(card.printing_id) + "?format=image&version=small"
  : "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(card.name) + "&format=image&version=small";

function SpeculationRow({ card, direction, index, onOpen }: { card: Speculation; direction: "upside" | "downside"; index: number; onOpen: (card: Speculation) => void }) {
  const change = card.projected_change_pct;
  const thesis = card.drivers?.[0] || card.news_catalysts?.[0]?.label;
  return <article className="spec-row">
    <button className="spec-thumb-button" type="button" onClick={() => onOpen(card)} aria-label={"Enlarge " + card.name + " card"}><img className="spec-thumb" src={cardArt(card)} alt={card.name + " card"} loading="lazy"/></button>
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
      </div>
      <details className="spec-thesis">
        <summary>Why it's on the list</summary>
        {card.status === "research" ? <p>{card.catalyst || thesis || "Source-backed market evidence has surfaced this printing for review."}</p> : thesis ? <p>{thesis}</p> : <p>The model identified a {direction === "upside" ? "positive" : "negative"} price setup from available market history. A stronger catalyst explanation is not yet available.</p>}
        {card.status === "research" ? <p>Research lead only. {card.price_metric ? "Price metric: " + card.price_metric + "." : "A comparable current price has not yet been verified."} {card.quality_flags?.length ? "Quality checks: " + card.quality_flags.join(", ") + "." : ""}</p> : null}
        {card.news_catalysts?.[0] ? <a href={card.news_catalysts[0].url} target="_blank" rel="noreferrer">{card.news_catalysts[0].title} ↗</a> : null}
        <p>7-day move: {card.change_7d_pct == null ? "—" : (card.change_7d_pct > 0 ? "+" : "") + card.change_7d_pct.toFixed(1) + "%"} · 30-day move: {card.change_30d_pct == null ? "—" : (card.change_30d_pct > 0 ? "+" : "") + card.change_30d_pct.toFixed(1) + "%"}</p>
      </details>
    </div>
  </article>;
}

function CrossPrintingRow({ card, index, onOpen }: { card: Speculation; index: number; onOpen: (card: Speculation) => void }) {
  return <article className="spec-row">
    <button className="spec-thumb-button" type="button" onClick={() => onOpen(card)} aria-label={"Enlarge " + card.name + " foil or premium card"}><img className="spec-thumb" src={cardArt(card)} alt={card.name + " premium printing"} loading="lazy"/></button>
    <div className="spec-row-main">
      <div className="spec-row-top">
        <span className="spec-rank">{index + 1}.</span>
        <b className="spec-name">{card.name}</b>
        <strong className="spec-change">{card.cross_printing_lag_score == null ? "—" : Math.round(card.cross_printing_lag_score) + "/100"}</strong>
      </div>
      <div className="spec-meta">{(card.set_code || "Unknown set").toUpperCase()} · {card.price_finish || "premium"} · Lagging premium demand research</div>
      <div className="spec-prices">
        <span>Premium now <b>{money(card.latest_price)}</b></span>
        <span>Base copy <b>{money(card.cross_printing_base_price)}</b></span>
      </div>
      <details className="spec-thesis">
        <summary>Why this premium version is interesting</summary>
        <p>{card.cross_printing_lag_reason || "The accessible base printing is gaining momentum while this version has not yet followed."}</p>
        <p>Base 7-day movement: {card.cross_printing_base_change_7d_pct == null ? "—" : (card.cross_printing_base_change_7d_pct > 0 ? "+" : "") + card.cross_printing_base_change_7d_pct.toFixed(1) + "%"} · Premium 7-day movement: {card.cross_printing_premium_change_7d_pct == null ? "—" : (card.cross_printing_premium_change_7d_pct > 0 ? "+" : "") + card.cross_printing_premium_change_7d_pct.toFixed(1) + "%"}</p>
        <p>Research lead only. This is not a price forecast, probability of appreciation, or buy instruction.</p>
      </details>
    </div>
  </article>;
}

export default function Home() {
  const [upside, setUpside] = useState<Speculation[]>([]);
  const [downside, setDownside] = useState<Speculation[]>([]);
  const [crossPrintingLagging, setCrossPrintingLagging] = useState<Speculation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selectedSpec, setSelectedSpec] = useState<Speculation | null>(null);

  useEffect(() => {
    if (!selectedSpec) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const closeOnEscape = (event: KeyboardEvent) => { if (event.key === "Escape") setSelectedSpec(null); };
    window.addEventListener("keydown", closeOnEscape);
    return () => { document.body.style.overflow = previousOverflow; window.removeEventListener("keydown", closeOnEscape); };
  }, [selectedSpec]);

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
        setCrossPrintingLagging(Array.isArray(groups.cross_printing_lagging) ? groups.cross_printing_lagging as Speculation[] : []);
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
    <SiteNav status="30-day market outlook" />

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
        {upside.length ? <div className="spec-list">{upside.map((card, index) => <SpeculationRow key={card.printing_id || card.name} card={card} direction="upside" index={index} onOpen={setSelectedSpec}/>)}</div> : <div className="spec-empty">{loading ? "Collecting forecasts…" : "No positive forecasts currently meet the model's criteria. Vectra won't pad the list with weak candidates."}</div>}
      </section>

      <section className="spec-panel">
        <header className="spec-panel-heading">
          <div><span className="spec-heading-mark spec-negative-bg">↘</span><div><h2>Potential to fall</h2><p>Forecasts first, then emerging research leads</p></div></div>
          <b>{downside.length}/15</b>
        </header>
        {downside.length ? <div className="spec-list">{downside.map((card, index) => <SpeculationRow key={card.printing_id || card.name} card={card} direction="downside" index={index} onOpen={setSelectedSpec}/>)}</div> : <div className="spec-empty">{loading ? "Collecting forecasts…" : "No negative forecasts currently meet the model's criteria. Vectra won't pad the list with weak candidates."}</div>}
      </section>
    </section>

    <section className="spec-panel cross-printing-panel" aria-label="Cross-printing lagging demand opportunities">
      <header className="spec-panel-heading">
        <div><span className="spec-heading-mark">↗</span><div><h2>Premium versions that may be lagging</h2><p>Foils and special printings whose accessible base copy is gaining demand first</p></div></div>
        <b>{crossPrintingLagging.length}/15</b>
      </header>
      <p className="spec-meta">These are cross-printing research leads, not calibrated forecasts. Vectra requires fresh price history and a material base-to-premium price gap before surfacing a candidate.</p>
      {crossPrintingLagging.length ? <div className="spec-list">{crossPrintingLagging.map((card, index) => <CrossPrintingRow key={card.printing_variant_id || card.printing_id || card.name} card={card} index={index} onOpen={setSelectedSpec}/>)}</div> : <div className="spec-empty">{loading ? "Comparing base and premium printing momentum…" : "No premium printing currently meets the lagging-demand criteria."}</div>}
    </section>

    {selectedSpec ? <div className="spec-preview-backdrop" role="presentation" onClick={() => setSelectedSpec(null)}>
      <section className="spec-preview-dialog" role="dialog" aria-modal="true" aria-labelledby="spec-preview-title" onClick={(event) => event.stopPropagation()}>
        <div className="spec-preview-content">
          <div className="spec-preview-art-wrap"><img className="spec-preview-art" src={cardArt(selectedSpec)} alt={selectedSpec.name + " enlarged card"} /></div>
          <div className="spec-preview-details">
            <div className="eyebrow">Card details · {selectedSpec.status === "research" ? "Research lead" : "Forecast"}</div>
            <h2 id="spec-preview-title">{selectedSpec.name}</h2>
            <p>{(selectedSpec.set_code || "Unknown set").toUpperCase()} · {selectedSpec.price_finish || "market"} printing</p>
            <div className="spec-preview-metrics">
              <div><span>Current market</span><b>{money(selectedSpec.latest_price)}</b></div>
              <div><span>30-day estimate</span><b>{selectedSpec.status === "research" ? "Not forecast yet" : money(selectedSpec.projected_price)}</b></div>
              <div><span>Projected change</span><b>{selectedSpec.projected_change_pct == null ? "—" : (selectedSpec.projected_change_pct > 0 ? "+" : "") + selectedSpec.projected_change_pct.toFixed(1) + "%"}</b></div>
              <div><span>Model confidence</span><b>{selectedSpec.confidence_pct == null ? "Building" : Math.round(selectedSpec.confidence_pct) + "%"}</b></div>
              <div><span>7-day movement</span><b>{selectedSpec.change_7d_pct == null ? "—" : (selectedSpec.change_7d_pct > 0 ? "+" : "") + selectedSpec.change_7d_pct.toFixed(1) + "%"}</b></div>
              <div><span>30-day movement</span><b>{selectedSpec.change_30d_pct == null ? "—" : (selectedSpec.change_30d_pct > 0 ? "+" : "") + selectedSpec.change_30d_pct.toFixed(1) + "%"}</b></div>
            </div>
            <p className="spec-preview-thesis">{selectedSpec.catalyst || selectedSpec.drivers?.[0] || selectedSpec.news_catalysts?.[0]?.label || "Vectra is monitoring this printing as a potential market opportunity."}</p>
            {selectedSpec.quality_flags?.length ? <p className="spec-preview-note">Quality checks: {selectedSpec.quality_flags.join(", ")}</p> : null}
            {selectedSpec.news_catalysts?.[0] ? <a href={selectedSpec.news_catalysts[0].url} target="_blank" rel="noreferrer">{selectedSpec.news_catalysts[0].title} ↗</a> : null}
          </div>
        </div>
        <div className="spec-preview-actions"><button type="button" className="spec-preview-close" onClick={() => setSelectedSpec(null)}>Close</button></div>
      </section>
    </div> : null}

    <footer className="notice">Forecasts are speculative estimates based on available market data. They are not financial advice, guaranteed prices, or confirmed buy/sell signals.</footer>
  </main>;
}
