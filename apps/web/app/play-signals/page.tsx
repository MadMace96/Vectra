"use client";

import { useEffect, useState } from "react";

type AdoptionProviderTrend = {
  provider: string;
  window_days: number;
  sampling_method: string;
  current_inclusion_pct: number | null;
  prior_inclusion_pct: number | null;
  current_distinct_decks: number;
  prior_distinct_decks: number | null;
  current_sampled_decks: number;
  prior_sampled_decks: number | null;
  current_independent_builders: number;
  prior_independent_builders: number | null;
  growth_pct: number | null;
  status: string;
};

type AdoptionCard = {
  oracle_id: string;
  card_name: string;
  scryfall_id: string | null;
  set_code: string | null;
  collector_number: string | null;
  finish: string | null;
  image_uri: string | null;
  latest_observed_at: string;
  providers: AdoptionProviderTrend[];
  best_growth_pct: number | null;
};

type AdoptionResponse = {
  lookback_days: number;
  cards: AdoptionCard[];
  cards_with_adoption_evidence: number;
  observations_considered: number;
  market_wide: boolean;
  note: string;
  error?: string;
};

function pct(value: number | null) {
  if (value == null || !Number.isFinite(value)) return "—";
  return (value > 0 ? "+" : "") + value.toFixed(1) + "%";
}

function rate(value: number | null) {
  return value == null ? "—" : value.toFixed(2) + "%";
}

export default function PlaySignalsPage() {
  const [data, setData] = useState<AdoptionResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    fetch("/api/market/adoption?days=180&limit=50", { cache: "no-store" })
      .then(async (response) => {
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Adoption data is not available.");
        return result as AdoptionResponse;
      })
      .then((result) => {
        if (active) setData(result);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Could not load adoption signals.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  return (
    <main className="shell dashboard-shell">
      <header className="topbar">
        <a className="brand" href="/"><img className="brand-mark" src="/vectra-mark.svg" alt=""/><span>VECTRA OPTIMA</span></a>
        <nav className="nav">
          <a href="/">Market Movers</a>
          <a href="/play-signals" aria-current="page">Play signals</a>
          <a href="/collection">My collection</a>
          <a href="/decks">My decks</a>
          <a href="/portfolio">Speculation portfolio</a>
        </nav>
        <span className="status">Market-wide adoption</span>
      </header>

      <section className="dashboard-hero market-hero">
        <div>
          <div className="eyebrow">Before the repricing</div>
          <h1>Emerging play.<br/><span>Unpriced demand.</span></h1>
          <p className="market-scope-note">Find cards gaining adoption before ordinary copies fully react. Adoption, catalysts and market prices remain separate evidence streams until they can be compared reliably.</p>
        </div>
        <div className="market-hero-stats">
          <div><b>{data?.cards_with_adoption_evidence ?? "—"}</b><span>Cards with adoption evidence</span></div>
          <div><b>{data?.observations_considered ?? "—"}</b><span>Source snapshots</span></div>
          <div><b>{data?.lookback_days ?? 180}d</b><span>Evidence lookback</span></div>
        </div>
      </section>

      <section className="market-movers-section">
        <div className="dashboard-section-head">
          <div><div className="eyebrow">Distinct deck inclusion</div><h2>Adoption acceleration</h2></div>
        </div>
        <p className="market-scope-note">Provider-specific deck inclusion rates compare equal-length windows using the same sampling method. A growing deck count alone is not enough if the sampled population also grew. These are adoption signals, not price forecasts.</p>
        {loading ? <div className="market-lane-empty">Loading adoption evidence…</div> : null}
        {error ? <div className="market-lane-empty">{error}</div> : null}
        {!loading && !error && (!data?.cards?.length) ? (
          <div className="market-lane-empty">
            No comparable adoption snapshots have been recorded yet. This page will populate when a connected deck-data provider submits dated, source-backed samples. Vectra will not invent adoption trends to fill the list.
          </div>
        ) : null}
        {data?.cards?.length ? (
          <div className="adoption-card-grid">
            {data.cards.map((card) => (
              <article className="panel adoption-card" key={card.oracle_id}>
                <div className="adoption-card-head">
                  {card.image_uri ? <img src={card.image_uri} alt={card.card_name + " card art"} loading="lazy"/> : <div className="adoption-art-placeholder">MTG</div>}
                  <div>
                    <h3>{card.card_name}</h3>
                    <p>{card.set_code ? card.set_code.toUpperCase() : "Printing not supplied"}{card.collector_number ? " · #" + card.collector_number : ""}{card.finish ? " · " + card.finish : ""}</p>
                    <strong className={card.best_growth_pct != null && card.best_growth_pct >= 20 ? "mover-positive" : ""}>{pct(card.best_growth_pct)} adoption change</strong>
                  </div>
                </div>
                <div className="adoption-provider-list">
                  {card.providers.map((provider) => (
                    <div className="adoption-provider" key={provider.provider + provider.window_days + provider.sampling_method}>
                      <div className="adoption-provider-title"><b>{provider.provider}</b><span>{provider.window_days}d · {provider.status.replaceAll("_", " ")}</span></div>
                      <div className="adoption-provider-metrics">
                        <div><small>Prior inclusion</small><b>{rate(provider.prior_inclusion_pct)}</b></div>
                        <div><small>Current inclusion</small><b>{rate(provider.current_inclusion_pct)}</b></div>
                        <div><small>Change</small><b>{pct(provider.growth_pct)}</b></div>
                      </div>
                      <small>{provider.prior_distinct_decks ?? "—"} → {provider.current_distinct_decks} distinct decks · {provider.current_independent_builders} current builders · {provider.current_sampled_decks.toLocaleString()} sampled decks</small>
                    </div>
                  ))}
                </div>
                <small className="helper-text">Latest source snapshot: {new Date(card.latest_observed_at).toLocaleDateString()}</small>
              </article>
            ))}
          </div>
        ) : null}
      </section>
      <footer className="notice">{data?.note || "Adoption is not causation. Market movement and liquidity require independent verification."}</footer>
    </main>
  );
}
