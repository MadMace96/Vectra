"use client";

import { useEffect, useMemo, useState } from "react";

type Printing = { id?: string; set_name?: string; prices?: { usd?: string | null; usd_foil?: string | null; usd_etched?: string | null } };
type OwnedCard = { name: string; quantity: number; printing?: Printing };
type MarketSignal = {
  name: string; status: string; signal?: string; printing_id?: string; set_code?: string; price_finish?: string | null;
  latest_price?: number; projected_price?: number; projected_change_pct?: number;
  change_7d_pct?: number | null; change_30d_pct?: number | null; change_90d_pct?: number | null; confidence_pct?: number;
  price_high_90d?: number | null; price_low_90d?: number | null; drawdown_from_90d_high_pct?: number | null;
  range_position_90d_pct?: number | null; range_observations_90d?: number; price_range_90d_status?: string;
  observations?: number; history_days?: number; as_of?: string; drivers?: string[];
  news_catalyst_score?: number; price_only_projected_change_pct?: number;
  news_catalysts?: { title: string; url: string; label: string; impact_points: number; source?: string; historical_prior?: { samples: number; average_change_pct: number; positive_share_pct: number } | null }[];
  impact_score?: number; opportunity_direction?: "upside" | "downside" | "watch"; dip_type?: string | null; dip_explanation?: string | null;
  printings_count?: number | null; recent_printings_365d?: number | null; edhrec_rank?: number | null; supply_data_fresh?: boolean;
  supply_demand_profile?: string; printing_count_tier?: string; recent_printings_share_pct?: number | null;
  breakout_potential_score?: number; breakout_tier?: string; breakout_liquidity_status?: string; breakout_reason?: string;
  breakout_score_note?: string; market_segment?: string; breakout_demand_status?: string;
  breakout_price_quality_score?: number; breakout_price_quality_status?: string; price_observation_age_days?: number | null;
  price_observations_7d?: number; price_observations_30d?: number; price_observation_span_30d_days?: number;
  demand_evidence_count_30d?: number; demand_source_count_30d?: number;
  breakout_attention_score?: number; breakout_attention_status?: string;
  cultural_evidence_count_30d?: number; cultural_source_count_30d?: number; cultural_mentions_7d?: number;
  dip_recovery_score?: number; dip_recovery_eligible?: boolean; dip_recovery_status?: string; dip_recovery_pullback_pct?: number; dip_recovery_reason?: string;
  spike_exit_score?: number; spike_exit_eligible?: boolean;
  mover_period_days?: number; mover_change_pct?: number; mover_start_price?: number; mover_change_usd?: number;
  price_data_quality_score?: number; price_spike_anomaly?: boolean;
  spike_exit_status?: string; spike_exit_near_90d_high?: boolean; spike_exit_reason?: string;
};
type MarketCoverage = {
  total_active_market_printings: number;
  analyzed_printings: number;
  not_yet_analyzed_printings: number;
  universe_coverage_pct: number;
  printings_with_price_history: number;
  printings_with_fresh_price: number;
  printings_passing_quality_floor: number;
  printings_without_spike_anomaly: number;
  forecast_ready_printings: number;
  market_mover_eligible_by_period: Record<"7d" | "30d" | "90d", number>;
  analysis_limit: number;
  price_observation_granularity: string;
  hourly_refresh_explanation: string;
};
type MarketMoverEvaluation = {
  status: string;
  matured_runs: number;
  snapshot_printings: number;
  candidate_observations: number;
  evaluated: number;
  awaiting_maturity: number;
  awaiting_price_observation: number;
  groups: Array<{
    period_days: number;
    segment: string;
    direction: string;
    snapshot_count: number;
    evaluated: number;
    awaiting_maturity: number;
    awaiting_price_observation: number;
    mean_actual_change_pct: number | null;
    median_actual_change_pct: number | null;
    follow_through_rate_pct: number | null;
    rank_outcomes: Array<{ rank_band: string; candidate_count: number; mean_actual_change_pct: number; follow_through_rate_pct: number }>;
  }>;
  note: string;
};
type ResearchArticle = { title: string; url: string; source: string; published_at?: string | null; summary: string; category: string; matched_cards: string[]; match_type: string; catalyst_label: string };
type BreakoutHorizonEvaluation = { evaluated: number; mean_actual_change_pct: number | null; positive_return_share_pct: number | null; double_return_share_pct: number | null; triple_return_share_pct: number | null; five_x_return_share_pct: number | null };
type ModelEvaluation = { status: string; reliability_status?: string; evaluated_forecasts: number; directional_samples?: number; directional_accuracy_pct: number | null; mean_absolute_error_pct: number | null; printings_with_backtest: number; up_directional_samples?: number; up_directional_accuracy_pct?: number | null; down_directional_samples?: number; down_directional_accuracy_pct?: number | null; forecast_error_p80_pct?: number | null; model_beats_zero_change_baseline?: boolean | null; breakout_backtest?: { status: string; printings_considered: number; printings_evaluated: number; printings_with_90d_outcomes?: number; candidate_observations: number; horizons: Record<"7" | "30" | "90", BreakoutHorizonEvaluation>; method: string } };
type CatalystEvaluation = { status: string; events_checked: number; events_with_matches: number; summary: Record<string, { samples: number; average_change_pct: number | null; positive_share_pct: number | null }> };

const COLLECTION_KEY = "vectra-collection";
const money = (value?: number | null) => value == null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(value);
const cardArt = (signal: MarketSignal) => signal.printing_id
  ? "https://api.scryfall.com/cards/" + encodeURIComponent(signal.printing_id) + "?format=image&version=large"
  : "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(signal.name) + "&format=image&version=large";

function OpportunityCard({ signal, owned, evaluation }: { signal: MarketSignal; owned: boolean; evaluation: ModelEvaluation | null }) {
  const actualUp = (signal.change_7d_pct ?? 0) >= 15;
  const actualDown = (signal.change_7d_pct ?? 0) <= -15;
  const up = actualUp || signal.opportunity_direction === "upside";
  const down = actualDown || signal.opportunity_direction === "downside";
  const movement = signal.projected_change_pct ?? 0;
  const reason = signal.dip_recovery_reason || signal.spike_exit_reason || signal.breakout_reason || signal.drivers?.[0] || signal.news_catalysts?.[0]?.label;
  const predictedUp = signal.opportunity_direction === "upside";
  const predictedDown = signal.opportunity_direction === "downside";
  const evaluationReady = !!evaluation && evaluation.evaluated_forecasts >= 30 && (evaluation.directional_samples || 0) >= 20;
  const predictability = !evaluationReady ? null : predictedUp ? evaluation?.up_directional_accuracy_pct : predictedDown ? evaluation?.down_directional_accuracy_pct : null;
  const predictabilitySamples = predictedUp ? evaluation?.up_directional_samples || 0 : predictedDown ? evaluation?.down_directional_samples || 0 : 0;
  const errorBand = !evaluationReady || evaluation?.forecast_error_p80_pct == null ? null : evaluation.forecast_error_p80_pct;
  const rangeLowChange = errorBand == null ? null : Math.max(-99, movement - errorBand);
  const rangeHighChange = errorBand == null ? null : movement + errorBand;
  const rangeLowPrice = rangeLowChange == null || signal.latest_price == null ? null : signal.latest_price * (1 + rangeLowChange / 100);
  const rangeHighPrice = rangeHighChange == null || signal.latest_price == null ? null : signal.latest_price * (1 + rangeHighChange / 100);
  return <article className="opportunity-card">
    <div className="opportunity-art-wrap"><img className="opportunity-art" src={cardArt(signal)} alt={signal.name + " card art"} loading="lazy"/>
      <span className={"opportunity-direction " + (up ? "up" : down ? "down" : "flat")}>{actualUp ? "Rising" : actualDown ? "Falling" : up ? "Potential rise" : down ? "Potential drop" : "Watch"}</span>
    </div>
    <div className="opportunity-content">
      <div className="opportunity-card-heading"><div><h3>{signal.name}</h3><small>{(signal.set_code || "Printing").toUpperCase()} · {owned ? "Owned" : "Market-wide"}</small></div><span className={"opportunity-change " + (movement >= 0 ? "positive" : "negative")}>{movement > 0 ? "+" : ""}{movement.toFixed(1)}%</span></div>
      <div className="opportunity-prices"><span><small>Now</small><b>{money(signal.latest_price)}</b></span><span><small>30-day estimate</small><b>{money(signal.projected_price)}</b></span></div>
      <div className="opportunity-prices"><span><small>7-day actual move</small><b>{signal.change_7d_pct == null ? "—" : (signal.change_7d_pct > 0 ? "+" : "") + signal.change_7d_pct.toFixed(1) + "%"}</b></span><span><small>30-day actual move</small><b>{signal.change_30d_pct == null ? "—" : (signal.change_30d_pct > 0 ? "+" : "") + signal.change_30d_pct.toFixed(1) + "%"}</b></span></div>
      {signal.dip_recovery_score != null && signal.dip_recovery_eligible ? <div className="opportunity-prices"><span><small>Dip recovery rank</small><b>{signal.dip_recovery_score.toFixed(1)} / 100</b></span><span><small>Below 90-day high</small><b>{signal.dip_recovery_pullback_pct?.toFixed(1) ?? "—"}%</b></span></div> : null}
      {signal.spike_exit_score != null && signal.spike_exit_eligible ? <div className="opportunity-prices"><span><small>Spike exit review rank</small><b>{signal.spike_exit_score.toFixed(1)} / 100</b></span><span><small>Near 90-day high</small><b>{signal.spike_exit_near_90d_high ? "Yes" : "Not confirmed"}</b></span></div> : null}
      {signal.breakout_potential_score != null ? <><div className="opportunity-prices"><span><small>Breakout potential score</small><b>{signal.breakout_potential_score.toFixed(1)} / 100 · {(signal.breakout_tier || "research").replaceAll("_", " ")}</b></span><span><small>Liquidity evidence</small><b>{(signal.breakout_liquidity_status || "unverified").replaceAll("_", " ")}</b></span></div><p className="helper-text">Sales-demand evidence: {(signal.breakout_demand_status || "unavailable").replaceAll("_", " ")} · Cultural attention: {(signal.breakout_attention_status || "unavailable").replaceAll("_", " ")} ({signal.breakout_attention_score?.toFixed(1) ?? "—"} / 100 · {signal.cultural_evidence_count_30d ?? 0} evidence items / {signal.cultural_source_count_30d ?? 0} sources · {signal.cultural_mentions_7d ?? 0} mentions in 7 days). Price-history quality: {(signal.breakout_price_quality_status || "not measured").replaceAll("_", " ")} ({signal.breakout_price_quality_score?.toFixed(0) ?? "—"} / 100 · {signal.price_observations_30d ?? "—"} observations / 30 days · latest {signal.price_observation_age_days == null ? "—" : signal.price_observation_age_days + "d ago"}).</p></> : null}
      <div className="opportunity-prices forecast-range"><span><small>Historical error guide · 30 days</small><b>{rangeLowPrice == null || rangeHighPrice == null ? "Building history" : money(rangeLowPrice) + " – " + money(rangeHighPrice)}</b><small>{rangeLowChange == null || rangeHighChange == null ? "Not enough reliable backtest data" : (rangeLowChange > 0 ? "+" : "") + rangeLowChange.toFixed(1) + "% to " + (rangeHighChange > 0 ? "+" : "") + rangeHighChange.toFixed(1) + "% · not a probability interval"}</small></span><span><small>Directional predictability</small><b>{predictability == null || predictabilitySamples < 20 ? "Building" : predictability.toFixed(1) + "%"}</b><small>{predictabilitySamples} historical {predictedUp ? "rise" : predictedDown ? "drop" : "direction"} tests</small></span></div>
      {reason || signal.dip_explanation || signal.supply_data_fresh ? <details className="opportunity-details"><summary>Why this signal?</summary>{reason ? <p>{reason}</p> : null}{signal.news_catalysts?.[0] ? <a href={signal.news_catalysts[0].url} target="_blank" rel="noreferrer">{signal.news_catalysts[0].title} ↗</a> : null}{signal.dip_type ? <p><b>Dip type:</b> {signal.dip_type.replaceAll("_", " ")}</p> : null}{signal.dip_explanation ? <p>{signal.dip_explanation}</p> : null}{signal.change_90d_pct != null ? <p>90-day price trend: {signal.change_90d_pct > 0 ? "+" : ""}{signal.change_90d_pct.toFixed(1)}%</p> : null}{signal.price_high_90d != null && signal.price_low_90d != null ? <p>90-day range: {money(signal.price_low_90d)} – {money(signal.price_high_90d)}{signal.drawdown_from_90d_high_pct != null ? " · " + Math.abs(signal.drawdown_from_90d_high_pct).toFixed(1) + "% below high" : ""}{signal.range_position_90d_pct != null ? " · " + signal.range_position_90d_pct.toFixed(1) + "% through range" : ""}</p> : signal.price_range_90d_status === "sparse" || signal.price_range_90d_status === "partial" ? <p>90-day price range is incomplete ({signal.range_observations_90d ?? 0} observations); discount depth is not yet reliable.</p> : null}{signal.supply_data_fresh ? <p>Lifetime printings: {signal.printings_count ?? "—"} · New printings in 12 months: {signal.recent_printings_365d ?? "—"}{signal.edhrec_rank ? " · EDHREC rank: " + signal.edhrec_rank : ""}{signal.supply_demand_profile && signal.supply_demand_profile !== "insufficient_evidence" ? " · " + signal.supply_demand_profile.replaceAll("_", " ") : ""}</p> : <p>Printing supply data is being collected.</p>}</details> : null}
    </div>
  </article>;
}

export default function Home() {
  const [ownedNames, setOwnedNames] = useState<Set<string>>(new Set());
  const [signals, setSignals] = useState<MarketSignal[]>([]);
  const [breakoutSignals, setBreakoutSignals] = useState<MarketSignal[]>([]);
  const [provisionalBreakouts, setProvisionalBreakouts] = useState<MarketSignal[]>([]);
  const [premiumCandidates, setPremiumCandidates] = useState<MarketSignal[]>([]);
  const [dipCandidates, setDipCandidates] = useState<MarketSignal[]>([]);
  const [spikeExitCandidates, setSpikeExitCandidates] = useState<MarketSignal[]>([]);
  const [premiumExitCandidates, setPremiumExitCandidates] = useState<MarketSignal[]>([]);
  const [marketMovers, setMarketMovers] = useState<Record<string, { gainers: MarketSignal[]; losers: MarketSignal[]; premium_gainers: MarketSignal[]; premium_losers: MarketSignal[] }>>({});
  const [marketCoverage, setMarketCoverage] = useState<MarketCoverage | null>(null);
  const [moverEvaluation, setMoverEvaluation] = useState<MarketMoverEvaluation | null>(null);
  const [moverPeriod, setMoverPeriod] = useState<"7d" | "30d" | "90d">("7d");
  const [moverDirection, setMoverDirection] = useState<"gainers" | "losers">("gainers");
  const [showPremiumMovers, setShowPremiumMovers] = useState(false);
  const [selectedMover, setSelectedMover] = useState<MarketSignal | null>(null);
  const [forecastWarmup, setForecastWarmup] = useState("");
  const [research, setResearch] = useState<ResearchArticle[]>([]);
  const [researchStatus, setResearchStatus] = useState("Loading market research…");
  const [evaluation, setEvaluation] = useState<ModelEvaluation | null>(null);
  const [catalystEvaluation, setCatalystEvaluation] = useState<CatalystEvaluation | null>(null);

  useEffect(() => {
    if (!selectedMover) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSelectedMover(null);
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", closeOnEscape);
    };
  }, [selectedMover]);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(COLLECTION_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      if (Array.isArray(parsed)) setOwnedNames(new Set(parsed.filter((card: any) => card && typeof card.name === "string").map((card: any) => card.name.toLowerCase().trim())));
    } catch { /* Dashboard remains available if local storage is malformed. */ }
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/market/signals?limit=15&days=90", { cache: "no-store" })
      .then(async (response) => { const result = await response.json(); if (!response.ok) throw new Error(result.error || "Market signals are unavailable."); return result; })
      .then((result) => {
        if (cancelled) return;
        const rows = Array.isArray(result.signals) ? result.signals as MarketSignal[] : [];
        setSignals(rows.filter((item) => item.status === "forecast"));
        setMarketMovers(result.market_movers && typeof result.market_movers === "object" ? result.market_movers : {});
        setMarketCoverage(result.market_coverage && typeof result.market_coverage === "object" ? result.market_coverage as MarketCoverage : null);
        const groups = result.opportunity_groups && typeof result.opportunity_groups === "object" ? result.opportunity_groups : {};
        setBreakoutSignals(Array.isArray(groups.breakout) ? groups.breakout as MarketSignal[] : []);
        setProvisionalBreakouts(Array.isArray(groups.breakout_provisional) ? groups.breakout_provisional as MarketSignal[] : []);
        setPremiumCandidates(Array.isArray(groups.premium_collector) ? groups.premium_collector as MarketSignal[] : []);
        setDipCandidates(Array.isArray(groups.buy_the_dip) ? groups.buy_the_dip as MarketSignal[] : []);
        setSpikeExitCandidates(Array.isArray(groups.sell_on_spike) ? groups.sell_on_spike as MarketSignal[] : []);
        setPremiumExitCandidates(Array.isArray(groups.premium_spike_exit) ? groups.premium_spike_exit as MarketSignal[] : []);
        const analyzed = Number(result.tracked ?? 0);
        const ready = Number(result.forecast_ready ?? 0);
        const reasons = result.insufficient_data_reasons && typeof result.insufficient_data_reasons === "object"
          ? result.insufficient_data_reasons as Record<string, number> : {};
        const minimumHistory = Object.entries(reasons).find(([reason]) => reason.includes("7 observations across 7 calendar days"));
        const noHistory = Object.entries(reasons).find(([reason]) => reason.includes("No valid market observations"));
        if (ready === 0 && analyzed > 0 && minimumHistory) {
          setForecastWarmup(`Fresh price history is rebuilding. 0 of ${analyzed.toLocaleString()} tracked printings currently meet the seven-observation, seven-day minimum; ${minimumHistory[1].toLocaleString()} need more recent observations.`);
        } else if (ready === 0 && analyzed > 0 && noHistory) {
          setForecastWarmup(`Fresh price history is rebuilding. ${noHistory[1].toLocaleString()} tracked printings do not yet have usable recent price observations.`);
        } else if (ready < analyzed && analyzed > 0) {
          setForecastWarmup(`${ready.toLocaleString()} of ${analyzed.toLocaleString()} tracked printings currently have enough recent history for a forecast.`);
        } else {
          setForecastWarmup("");
        }
        const articles = Array.isArray(result.research_articles) ? result.research_articles as ResearchArticle[] : [];
        setResearch(articles);
        setResearchStatus(result.research_status || "Research feed checked");
      })
      .catch((error) => { if (!cancelled) setForecastWarmup(error instanceof Error ? error.message : "Market analysis unavailable."); });
    fetch("/api/market/movers/evaluation?limit_runs=90", { cache: "no-store" }).then(async (response) => { const result = await response.json(); if (!response.ok) throw new Error("Market mover evaluation unavailable"); return result; }).then((result) => { if (!cancelled) setMoverEvaluation(result as MarketMoverEvaluation); }).catch(() => {});
    fetch("/api/market/evaluation?days=183&limit=200&include_breakout_backtest=true", { cache: "no-store" }).then(async (response) => { const result = await response.json(); if (!response.ok) throw new Error("Evaluation unavailable"); return result; }).then((result) => { if (!cancelled) setEvaluation(result as ModelEvaluation); }).catch(() => {});
    fetch("/api/market/catalysts/evaluation?limit=500", { cache: "no-store" }).then(async (response) => { const result = await response.json(); if (!response.ok) throw new Error("Catalyst evaluation unavailable"); return result; }).then((result) => { if (!cancelled) setCatalystEvaluation(result as CatalystEvaluation); }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  const ranked = useMemo(() => [...signals].sort((a, b) => (b.impact_score ?? Math.abs(b.projected_change_pct || 0)) - (a.impact_score ?? Math.abs(a.projected_change_pct || 0))), [signals]);
  const spikes = ranked.filter((item) => item.opportunity_direction === "upside").length;
  const drops = ranked.filter((item) => item.opportunity_direction === "downside").length;
  const premiumCollectorDips = premiumCandidates.filter((item) => item.opportunity_direction === "downside" || (item.change_7d_pct ?? 0) <= -15);
  const premiumCollectorWatch = premiumCandidates.filter((item) => !premiumCollectorDips.some((dip) => (dip.printing_id || dip.name) === (item.printing_id || item.name)));

  return <main className="shell dashboard-shell">
    <header className="topbar">
      <a className="brand" href="/"><img className="brand-mark" src="/vectra-mark.svg" alt=""/><span>VECTRA OPTIMA</span></a>
      <nav className="nav"><a href="/" aria-current="page">Market Movers</a><a href="/play-signals">Play signals</a><a href="/collection">My collection</a><a href="/decks">My decks</a><a href="/portfolio">Speculation portfolio</a></nav>
      <span className="status">Speculation intelligence</span>
    </header>

    <section className="dashboard-hero market-hero">
      <div><div className="eyebrow">Market overview</div><h1>Know the market.<br/><span>Spot the move.</span></h1>
        <div className="dashboard-actions"><a className="primary-button" href="/collection">My collection</a><a className="secondary-button" href="/decks">My decks</a><a className="secondary-button" href="/portfolio">Portfolio</a></div>
      </div>
      <div className="market-hero-stats">
        <div><b>{evaluation && evaluation.evaluated_forecasts >= 30 && (evaluation.directional_samples || 0) >= 20 && evaluation.directional_accuracy_pct != null ? evaluation.directional_accuracy_pct + "%" : "Building"}</b><span>Historical direction hit rate</span></div>
        <div><b>{evaluation?.evaluated_forecasts ?? "—"}</b><span>Tested forecasts</span></div>
        <div><b>{spikes + drops}</b><span>Market signals</span></div>
      </div>
    </section>
    <section className="market-movers-section">
      <div className="dashboard-section-head"><div><div className="eyebrow">What actually moved</div><h2>Market movers</h2></div></div>
      <p className="market-scope-note">Realized TCGplayer market-price changes, not predictions. Ranked by percentage movement; dollar change and start/end prices are shown for context. Thin, stale or anomalous price histories are filtered out. Premium treatments are kept separate.</p>
      {marketCoverage ? <div className="market-coverage-strip" aria-label="Market data coverage">
        <div><small>Universe analyzed</small><b>{marketCoverage.analyzed_printings.toLocaleString()} / {marketCoverage.total_active_market_printings.toLocaleString()}</b><span>{marketCoverage.universe_coverage_pct.toFixed(1)}% of active market printings · {marketCoverage.not_yet_analyzed_printings.toLocaleString()} outside the current analysis window</span></div>
        <div><small>With usable price history</small><b>{marketCoverage.printings_with_price_history.toLocaleString()}</b><span>{marketCoverage.printings_with_fresh_price.toLocaleString()} with a price no more than 3 days old</span></div>
        <div><small>Forecast-ready</small><b>{marketCoverage.forecast_ready_printings.toLocaleString()}</b><span>Pass the minimum history requirement</span></div>
        <div><small>Eligible movers · {moverPeriod}</small><b>{marketCoverage.market_mover_eligible_by_period[moverPeriod].toLocaleString()}</b><span>Before top-15 gainers / losers are selected</span></div>
      </div> : null}
      {marketCoverage ? <p className="helper-text market-refresh-note">{marketCoverage.hourly_refresh_explanation}</p> : null}
      {moverEvaluation ? <details className="panel mover-evaluation-panel">
        <summary><span>Forward test · realized mover follow-through</span><small>{moverEvaluation.evaluated.toLocaleString()} outcomes · {moverEvaluation.candidate_observations.toLocaleString()} recorded candidates</small></summary>
        {moverEvaluation.groups.length ? <div className="mover-evaluation-table-wrap"><table className="mover-evaluation-table">
          <thead><tr><th>Window</th><th>Segment</th><th>Direction</th><th>Tested</th><th>Follow-through</th><th>Mean next move</th></tr></thead>
          <tbody>{moverEvaluation.groups.map((group) => <tr key={group.period_days + "-" + group.segment + "-" + group.direction}>
            <td>{group.period_days}d</td><td>{group.segment.replaceAll("_", " ")}</td><td>{group.direction}</td><td>{group.evaluated} / {group.snapshot_count}</td>
            <td>{group.follow_through_rate_pct == null ? "Building" : group.follow_through_rate_pct.toFixed(1) + "%"}</td>
            <td>{group.mean_actual_change_pct == null ? "—" : (group.mean_actual_change_pct > 0 ? "+" : "") + group.mean_actual_change_pct.toFixed(2) + "%"}</td>
          </tr>)}</tbody>
        </table></div> : <p className="helper-text">{moverEvaluation.note}</p>}
        <p className="helper-text mover-evaluation-note">{moverEvaluation.awaiting_maturity.toLocaleString()} still aging into their forward window · {moverEvaluation.awaiting_price_observation.toLocaleString()} awaiting a usable future price. Follow-through is descriptive history, not an investment probability or proof of liquidity.</p>
      </details> : null}
      <div className="mover-controls">
        <div className="mover-periods" role="group" aria-label="Mover period">
          {(["7d", "30d", "90d"] as const).map((period) => <button key={period} className={moverPeriod === period ? "mover-control active" : "mover-control"} onClick={() => setMoverPeriod(period)}>{period === "7d" ? "Weekly" : period === "30d" ? "Monthly" : "3 months"}</button>)}
        </div>
        <div className="mover-periods" role="group" aria-label="Mover direction">
          <button className={moverDirection === "gainers" ? "mover-control active" : "mover-control"} onClick={() => setMoverDirection("gainers")}>Gainers</button>
          <button className={moverDirection === "losers" ? "mover-control active" : "mover-control"} onClick={() => setMoverDirection("losers")}>Losers</button>
        </div>
        <label className="mover-premium-toggle"><input type="checkbox" checked={showPremiumMovers} onChange={(event) => setShowPremiumMovers(event.target.checked)}/> Premium collector printings</label>
      </div>
      {(() => {
        const periodData = marketMovers[moverPeriod];
        const key = showPremiumMovers ? (moverDirection === "gainers" ? "premium_gainers" : "premium_losers") : moverDirection;
        const rows = periodData?.[key] || [];
        return rows.length ? <div className="mover-grid">{rows.map((item) => <article className="mover-card" role="button" tabIndex={0} aria-haspopup="dialog" aria-label={item.name + " market mover. Open full card and price details."} onClick={() => setSelectedMover(item)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); setSelectedMover(item); } }} key={moverPeriod + "-" + key + "-" + (item.printing_id || item.name)}>
          <div className="mover-card-summary">
            <img src={cardArt(item)} alt={item.name + " card art"} loading="lazy"/>
            <div className="mover-card-body"><b>{item.name}</b><span className="mover-card-set">{(item.set_code || "Unknown set").toUpperCase()} · {item.price_finish || "market"}</span>
              <strong className={moverDirection === "gainers" ? "mover-positive" : "mover-negative"}>{item.mover_change_pct! > 0 ? "+" : ""}{item.mover_change_pct!.toFixed(1)}%</strong>
              <span>{item.mover_change_usd! > 0 ? "+" : ""}{money(item.mover_change_usd)} over {moverPeriod === "7d" ? "7 days" : moverPeriod === "30d" ? "30 days" : "90 days"}</span>
              <small>{money(item.mover_start_price)} → {money(item.latest_price)}</small>
              <small className="mover-expand-hint">Tap or click to inspect</small>
            </div>
          </div>
        </article>)}</div> : <div className="market-lane-empty">No {showPremiumMovers ? "premium collector " : ""}{moverDirection} pass the {moverPeriod} data-quality filters right now. This is intentionally empty rather than ranking unreliable price changes.</div>;
      })()}
    </section>

    {selectedMover ? <div className="mover-preview-backdrop" role="presentation" onClick={() => setSelectedMover(null)}>
      <section className="mover-preview-dialog" role="dialog" aria-modal="true" aria-labelledby="mover-preview-title" onClick={(event) => event.stopPropagation()}>
        <button className="mover-preview-close" type="button" aria-label="Close card details" onClick={() => setSelectedMover(null)}>× <span>Close</span></button>
        <div className="mover-preview-layout">
          <div className="mover-preview-art-wrap"><img className="mover-preview-art" src={cardArt(selectedMover)} alt={selectedMover.name + " card"} /></div>
          <div className="mover-expanded-content">
            <div className="mover-expanded-heading"><div><b id="mover-preview-title">{selectedMover.name}</b><small>{(selectedMover.set_code || "Unknown set").toUpperCase()} · {selectedMover.price_finish || "market"} printing</small></div><strong className={(selectedMover.mover_change_pct ?? 0) >= 0 ? "mover-positive" : "mover-negative"}>{(selectedMover.mover_change_pct ?? 0) > 0 ? "+" : ""}{(selectedMover.mover_change_pct ?? 0).toFixed(1)}%</strong></div>
            <div className="mover-expanded-current"><span>Current market price</span><b>{money(selectedMover.latest_price)}</b><small>{(selectedMover.mover_change_usd ?? 0) > 0 ? "+" : ""}{money(selectedMover.mover_change_usd)} since {money(selectedMover.mover_start_price)} ({moverPeriod === "7d" ? "7-day" : moverPeriod === "30d" ? "30-day" : "90-day"} window)</small></div>
            <div className="mover-expanded-metrics">
              <div><span>7 days</span><b className={(selectedMover.change_7d_pct ?? 0) >= 0 ? "mover-positive" : "mover-negative"}>{selectedMover.change_7d_pct == null ? "—" : (selectedMover.change_7d_pct > 0 ? "+" : "") + selectedMover.change_7d_pct.toFixed(1) + "%"}</b></div>
              <div><span>30 days</span><b className={(selectedMover.change_30d_pct ?? 0) >= 0 ? "mover-positive" : "mover-negative"}>{selectedMover.change_30d_pct == null ? "—" : (selectedMover.change_30d_pct > 0 ? "+" : "") + selectedMover.change_30d_pct.toFixed(1) + "%"}</b></div>
              <div><span>90 days</span><b className={(selectedMover.change_90d_pct ?? 0) >= 0 ? "mover-positive" : "mover-negative"}>{selectedMover.change_90d_pct == null ? "—" : (selectedMover.change_90d_pct > 0 ? "+" : "") + selectedMover.change_90d_pct.toFixed(1) + "%"}</b></div>
              <div><span>90-day high</span><b>{money(selectedMover.price_high_90d)}</b></div>
              <div><span>90-day low</span><b>{money(selectedMover.price_low_90d)}</b></div>
              <div><span>Change in dollars</span><b className={(selectedMover.mover_change_pct ?? 0) >= 0 ? "mover-positive" : "mover-negative"}>{(selectedMover.mover_change_usd ?? 0) > 0 ? "+" : ""}{money(selectedMover.mover_change_usd)}</b></div>
            </div>
            <div className="mover-expanded-footer"><span>{selectedMover.price_observations_30d ?? 0} observations / 30d</span><span>Data quality {Math.round(selectedMover.price_data_quality_score || 0)}/100</span><span>{selectedMover.price_observation_age_days ?? "—"}d since latest observation</span></div>
            <small className="mover-expanded-note">Historical market-price movement, not a forecast or guaranteed sale price.</small>
          </div>
        </div>
      </section>
    </div> : null}

    <section className="market-opportunities">
      <div className="dashboard-section-head"><div><div className="eyebrow">Buy low · Sell high</div><h2>Buy and sell opportunities</h2></div>
      </div>
      <p className="market-scope-note">Candidates come from market-wide MTG discovery across formats and price tiers. Your collection only marks cards you own; it does not decide which cards appear. Each lane ranks a different type of opportunity; a falling price is not automatically a buy signal.</p>
      <div className="market-lanes-grid">
        {[
          { title: "High-dollar sell / exit signals", subtitle: "Established-value cards where the spike may offer an attractive exit before momentum fades.", rows: spikeExitCandidates.filter((item) => (item.latest_price ?? 0) >= 20 && item.market_segment !== "premium_collector"), empty: "No ordinary cards above $20 currently meet the spike-review criteria.", key: "high-spike" },
          { title: "High-dollar buy-the-dip", subtitle: "Higher-priced cards with a potentially recoverable pullback—not simply a falling price.", rows: dipCandidates.filter((item) => (item.latest_price ?? 0) >= 20 && item.market_segment !== "premium_collector"), empty: "No ordinary cards above $20 currently meet the dip-recovery criteria.", key: "high-dip" },
          { title: "Percentage breakout buys", subtitle: "Lower-priced cards with outsized percentage momentum and breakout evidence, weighed against absolute dollar upside.", rows: [...new Map([...breakoutSignals, ...provisionalBreakouts].filter((item) => (item.latest_price ?? 0) >= 0.5 && (item.latest_price ?? 0) < 20).map((item): [string, MarketSignal] => [item.printing_id || item.name, item])).values()], empty: "No lower-priced cards currently meet the breakout-evidence criteria.", key: "pct-spike" },
          { title: "Percentage buy-the-dip", subtitle: "Lower-priced cards with meaningful pullbacks and signs that recovery may be plausible.", rows: dipCandidates.filter((item) => (item.latest_price ?? 0) >= 0.5 && (item.latest_price ?? 0) < 20), empty: "No lower-priced cards currently meet the dip-recovery criteria.", key: "pct-dip" }
        ].map((lane) => <section className="market-lane" key={lane.key}>
          <div className="market-lane-heading"><div><h3>{lane.title}</h3><p>{lane.subtitle}</p></div><span>{lane.rows.length} / 15</span></div>
          {lane.rows.length ? <div className="opportunity-grid">{lane.rows.slice(0, 15).map((signal) => <OpportunityCard key={lane.key + "-" + (signal.printing_id || signal.name)} signal={signal} owned={ownedNames.has(signal.name.toLowerCase().trim())} evaluation={evaluation}/>)}</div> : <div className="market-lane-empty">{lane.empty}</div>}
        </section>)}
      </div>
      {premiumExitCandidates.length ? <div className="opportunity-group"><div className="opportunity-group-heading"><h3>Premium collector spikes · exit review</h3><span>{premiumExitCandidates.length} candidates</span></div><p className="market-scope-note">Serialized, showcase and special-treatment printings stay isolated from ordinary-card rankings. These are collector-market exit signals, not interchangeable with playable-card spikes.</p><div className="opportunity-grid">{premiumExitCandidates.map((signal) => <OpportunityCard key={"premium-exit-" + (signal.printing_id || signal.name)} signal={signal} owned={ownedNames.has(signal.name.toLowerCase().trim())} evaluation={evaluation}/>)}</div></div> : <div className="opportunity-group"><h3>Premium collector spikes · exit review</h3><p className="helper-text">No premium collector printings currently meet the spike criteria.</p></div>}
      {premiumCollectorDips.length ? <div className="opportunity-group"><div className="opportunity-group-heading"><h3>Premium collector dips</h3><span>{premiumCollectorDips.length} printings</span></div><p className="market-scope-note">Premium and serialized printings with downside movement. Collector-market pullbacks are evaluated separately from ordinary-card dip opportunities.</p><div className="opportunity-grid">{premiumCollectorDips.map((signal) => <OpportunityCard key={"premium-dip-" + (signal.printing_id || signal.name)} signal={signal} owned={ownedNames.has(signal.name.toLowerCase().trim())} evaluation={evaluation}/>)}</div></div> : <div className="opportunity-group"><h3>Premium collector dips</h3><p className="helper-text">No premium collector printings currently show a qualifying downside move.</p></div>}
      {premiumCollectorWatch.length ? <div className="opportunity-group"><div className="opportunity-group-heading"><h3>Premium collector watch</h3><span>{premiumCollectorWatch.length} printings</span></div><p className="market-scope-note">Special treatments, promotional and premium printings remain a separate collector-market segment.</p><div className="opportunity-grid">{premiumCollectorWatch.map((signal) => <OpportunityCard key={"premium-" + (signal.printing_id || signal.name)} signal={signal} owned={ownedNames.has(signal.name.toLowerCase().trim())} evaluation={evaluation}/>)}</div></div> : null}
    </section>

    <section className="dashboard-lower-grid market-lower-grid">
      <article className="panel dashboard-intel-panel">
        <div className="model-score-head"><div><div className="eyebrow">Model performance</div><h2>Prediction accuracy</h2></div><strong>{evaluation && evaluation.evaluated_forecasts >= 30 && (evaluation.directional_samples || 0) >= 20 && evaluation.directional_accuracy_pct != null ? evaluation.directional_accuracy_pct + "%" : "Building"}</strong></div>
        <p className="model-score-note">{evaluation?.evaluated_forecasts ? evaluation.evaluated_forecasts + " historical 30-day forecasts · " + evaluation.printings_with_backtest + " printings tested" : "Accuracy will appear when enough historical outcomes are available."}</p>
        {evaluation?.mean_absolute_error_pct != null ? <div className="model-score-meta"><span>Average forecast error</span><b>{evaluation.mean_absolute_error_pct.toFixed(2)}%</b></div> : null}
        {evaluation?.model_beats_zero_change_baseline != null ? <div className="model-score-meta"><span>Beats no-change baseline</span><b>{evaluation.model_beats_zero_change_baseline ? "Yes" : "Not yet"}</b></div> : null}
        <p className="helper-text">Historical test results, not a guarantee. Accuracy measures direction, not profit.</p>
        {evaluation?.breakout_backtest ? <>
          <div className="eyebrow">Breakout backtest · price-only baseline</div>
          <p className="model-score-note">{evaluation.breakout_backtest.candidate_observations} non-overlapping candidate windows across {evaluation.breakout_backtest.printings_evaluated} of {evaluation.breakout_backtest.printings_considered} tracked market printings · {evaluation.breakout_backtest.printings_with_90d_outcomes ?? 0} with 90-day outcomes · {evaluation.breakout_backtest.status.replaceAll("_", " ")}</p>
          {(["7", "30", "90"] as const).map((horizon) => {
            const result = evaluation.breakout_backtest!.horizons[horizon];
            return <div className="model-score-meta" key={horizon}><span>{horizon}-day realized outcomes · {result.evaluated} samples</span><b>{result.mean_actual_change_pct == null ? "—" : (result.mean_actual_change_pct > 0 ? "+" : "") + result.mean_actual_change_pct.toFixed(1) + "% avg"} · {result.positive_return_share_pct == null ? "—" : result.positive_return_share_pct.toFixed(0) + "% positive"} · {result.double_return_share_pct == null ? "—" : result.double_return_share_pct.toFixed(0) + "% ≥2×"} · {result.triple_return_share_pct == null ? "—" : result.triple_return_share_pct.toFixed(0) + "% ≥3×"} · {result.five_x_return_share_pct == null ? "—" : result.five_x_return_share_pct.toFixed(0) + "% ≥5×"}</b></div>;
          })}
          <p className="helper-text">Walk-forward price-only baseline. These are realized historical returns, not forecasts; sales depth, cultural attention, catalysts and historical supply are not included.</p>
        </> : null}
      </article>
      <details className="panel research-disclosure"><summary><span><span className="eyebrow">Market context</span><b>News & catalysts</b></span><small>{research.length} updates</small></summary>
        <p className="small">{researchStatus}</p>
        {research.length ? research.slice(0, 5).map((article) => <article className="research-item" key={article.url}><div className="research-item-meta"><span>{article.source}</span><span>{article.category.replaceAll("_", " ")}</span></div><a href={article.url} target="_blank" rel="noreferrer"><b>{article.title}</b> ↗</a><p>{article.summary}</p></article>) : <p className="helper-text">No recent updates.</p>}
      </details>
    </section>

    <footer className="notice">Prices are estimates, not guaranteed sale prices. Predictions are not guarantees.</footer>
  </main>;
}
