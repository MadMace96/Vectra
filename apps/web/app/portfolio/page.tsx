"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";

type Summary = { open_lots: number; cards_remaining: number; cash_basis_remaining: number; credit_basis_remaining: number; store_credit_balance: number; original_cash_invested?: number; original_credit_deployed?: number; realized_cash_proceeds?: number; realized_credit_received?: number; realized_cash_pnl?: number; realized_credit_pnl?: number; accounting_note: string };
type Lot = { id?: number; lot_id: number; scryfall_id?: string | null; card_name: string; set_code?: string | null; finish: string; quantity: number; acquired_at?: string; acquisition_type?: string; cash_basis?: number; credit_basis?: number; cash_basis_remaining?: number; credit_basis_remaining?: number; market_price?: number | null; market_value?: number | null; unrealized_market_delta?: number | null; price_as_of?: string | null; price_status?: string; status?: string };
type LedgerRow = { id: number; type: string; card_name?: string; quantity?: number; amount?: number; cash_amount?: number; credit_amount?: number; market_value?: number; fee_amount?: number; basis_cash?: number; basis_credit?: number; occurred_at: string; description?: string };
type SellSignal = { name: string; printing_id?: string; latest_price?: number; spike_exit_score?: number; spike_exit_status?: string; spike_exit_reason?: string; spike_exit_eligible?: boolean };
type Quote = { gross_market_value: number; online_net_cash: number; lgs_store_credit: number; credit_buying_power: number; promo_applied: boolean; online_minus_credit_face: number; online_minus_credit_buying_power: number };
const money = (v?: number | null) => v == null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(v);

export default function PortfolioPage() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [lots, setLots] = useState<Lot[]>([]);
  const [transactions, setTransactions] = useState<LedgerRow[]>([]);
  const [creditLedger, setCreditLedger] = useState<LedgerRow[]>([]);
  const [sellSignals, setSellSignals] = useState<SellSignal[]>([]);
  const [creditAmount, setCreditAmount] = useState("");
  const [creditDescription, setCreditDescription] = useState("Opening store-credit balance");
  const [walletPromoEligible, setWalletPromoEligible] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [cardQuery, setCardQuery] = useState("");
  const [cardSuggestions, setCardSuggestions] = useState<string[]>([]);
  const [printings, setPrintings] = useState<any[]>([]);
  const [selectedPrinting, setSelectedPrinting] = useState<any | null>(null);
  const [searchingCards, setSearchingCards] = useState(false);
  const [loadingPrintings, setLoadingPrintings] = useState(false);
  const [form, setForm] = useState({ card_name: "", scryfall_id: "", set_code: "", quantity: "1", acquisition_type: "cash", cash_basis: "", credit_basis: "", finish: "nonfoil", notes: "" });
  const [exit, setExit] = useState({ market_price: "", quantity: "1", online_fee_pct: "15", shipping_cost: "1", lgs_trade_pct: "60", promo_discount_pct: "15", promo_eligible: false });

  const load = useCallback(async () => {
    setError("");
    try {
      const [s, l, t, w, market] = await Promise.all([
        fetch("/api/portfolio/summary", { cache: "no-store" }),
        fetch("/api/portfolio/positions", { cache: "no-store" }),
        fetch("/api/portfolio/transactions", { cache: "no-store" }),
        fetch("/api/portfolio/store-credit/ledger", { cache: "no-store" }),
        fetch("/api/market/signals?limit=100&days=90", { cache: "no-store" }),
      ]);
      const sj = await s.json(), lj = await l.json(), tj = t.ok ? await t.json() : [], wj = w.ok ? await w.json() : [], mj = market.ok ? await market.json() : {};
      if (!s.ok) throw new Error(sj.detail || sj.error || "Portfolio summary unavailable.");
      if (!l.ok) throw new Error(lj.detail || lj.error || "Portfolio positions unavailable.");
      setSummary(sj); setLots(lj);
      setTransactions(Array.isArray(tj) ? tj : []);
      setCreditLedger(Array.isArray(wj) ? wj : []);
      const groups = mj.opportunity_groups || {};
      setSellSignals([...(Array.isArray(groups.sell_on_spike) ? groups.sell_on_spike : []), ...(Array.isArray(groups.premium_spike_exit) ? groups.premium_spike_exit : [])]);
    } catch (e) { setError(e instanceof Error ? e.message : "Portfolio unavailable."); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    const query = cardQuery.trim();
    if (query.length < 2 || (selectedPrinting && query === selectedPrinting.name)) { setCardSuggestions([]); return; }
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setSearchingCards(true);
      try {
        const response = await fetch("/api/scryfall/search?q=" + encodeURIComponent(query), { cache: "no-store", signal: controller.signal });
        const data = await response.json();
        setCardSuggestions(Array.isArray(data.cards) ? data.cards.slice(0, 10) : []);
      } catch { if (!controller.signal.aborted) setCardSuggestions([]); }
      finally { if (!controller.signal.aborted) setSearchingCards(false); }
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [cardQuery, selectedPrinting]);

  async function chooseCard(name: string) {
    setCardQuery(name); setCardSuggestions([]); setSelectedPrinting(null); setPrintings([]);
    setForm(current => ({ ...current, card_name: name, scryfall_id: "", set_code: "", finish: "nonfoil" }));
    setLoadingPrintings(true); setError("");
    try {
      const response = await fetch("/api/scryfall/printings?name=" + encodeURIComponent(name), { cache: "no-store" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Could not load printings.");
      const rows = Array.isArray(data.printings) ? data.printings : [];
      setPrintings(rows);
      if (rows.length) choosePrinting(rows[0]);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not load printings."); }
    finally { setLoadingPrintings(false); }
  }

  function choosePrinting(card: any) {
    const finishes: string[] = Array.isArray(card.finishes) ? card.finishes : ["nonfoil"];
    const finish = finishes.includes("nonfoil") ? "nonfoil" : finishes.includes("foil") ? "foil" : "etched";
    setSelectedPrinting(card);
    setForm(current => ({ ...current, card_name: card.name || current.card_name, scryfall_id: card.id || "", set_code: card.set || "", finish }));
  }

  async function addLot(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch("/api/portfolio/lots", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...form, scryfall_id: form.scryfall_id || null, quantity: Number(form.quantity), cash_basis: Number(form.cash_basis || 0), credit_basis: Number(form.credit_basis || 0), set_code: form.set_code || null }) });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Could not save acquisition.");
      setForm({ card_name: "", scryfall_id: "", set_code: "", quantity: "1", acquisition_type: "cash", cash_basis: "", credit_basis: "", finish: "nonfoil", notes: "" });
      setCardQuery(""); setSelectedPrinting(null); setPrintings([]);
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save acquisition."); }
    finally { setBusy(false); }
  }

  async function addCredit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch("/api/portfolio/store-credit/adjustments", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ amount: Number(creditAmount), description: creditDescription }) });
      const result = await response.json(); if (!response.ok) throw new Error(result.detail || "Could not record credit.");
      setCreditAmount(""); await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not record credit."); }
    finally { setBusy(false); }
  }

  async function recordExit(lot: Lot, mode: "online_sale" | "trade_in") {
    const quantityText = window.prompt(`Quantity to ${mode === "online_sale" ? "sell online" : "trade in"} (up to ${lot.quantity})`, String(lot.quantity));
    if (quantityText == null) return;
    const quantity = Number(quantityText);
    if (!Number.isInteger(quantity) || quantity < 1 || quantity > lot.quantity) { setError("Enter a valid quantity within the remaining lot."); return; }
    const priceText = window.prompt("Current agreed market price per card ($)", "");
    if (priceText == null) return;
    const marketPrice = Number(priceText);
    if (!Number.isFinite(marketPrice) || marketPrice <= 0) { setError("Enter a valid positive market price."); return; }
    const feeText = mode === "online_sale" ? window.prompt("Total marketplace/payment/shipping costs ($)", "0") : "0";
    if (feeText == null) return;
    const tradePct = mode === "trade_in" ? window.prompt("LGS trade-in percentage", "60") : "60";
    if (tradePct == null) return;
    setBusy(true); setError("");
    try {
      const response = await fetch(`/api/portfolio/lots/${lot.lot_id}/exit`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode, quantity, market_price_per_card: marketPrice, fee_amount: Number(feeText), trade_in_pct: Number(tradePct), notes: "" }) });
      const result = await response.json(); if (!response.ok) throw new Error(result.detail || "Could not record exit.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not record exit."); }
    finally { setBusy(false); }
  }

  async function recordDirectTrade(lot: Lot) {
    const incomingName = window.prompt("Name of the card(s) received");
    if (!incomingName) return;
    const outgoingQtyText = window.prompt("Quantity of this card traded", String(lot.quantity));
    if (outgoingQtyText == null) return;
    const outgoingQty = Number(outgoingQtyText);
    if (!Number.isInteger(outgoingQty) || outgoingQty < 1 || outgoingQty > lot.quantity) { setError("Enter a valid outgoing quantity."); return; }
    const incomingQtyText = window.prompt("Quantity of the incoming card", String(outgoingQty));
    if (incomingQtyText == null) return;
    const incomingQty = Number(incomingQtyText);
    if (!Number.isInteger(incomingQty) || incomingQty < 1) { setError("Enter a valid incoming quantity."); return; }
    const valueText = window.prompt("Agreed market value per outgoing card ($)", lot.market_price == null ? "" : String(lot.market_price));
    if (valueText == null) return;
    const value = Number(valueText);
    if (!Number.isFinite(value) || value <= 0) { setError("Enter a valid agreed market value."); return; }
    setBusy(true); setError("");
    try {
      const response = await fetch(`/api/portfolio/lots/${lot.lot_id}/direct-trade`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ outgoing_quantity: outgoingQty, incoming_card_name: incomingName, incoming_quantity: incomingQty, outgoing_market_value_per_card: value, notes: "" }) });
      const result = await response.json(); if (!response.ok) throw new Error(result.detail || "Could not record direct trade.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not record direct trade."); }
    finally { setBusy(false); }
  }

  async function calculateExit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch("/api/portfolio/exit-quote", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...exit, market_price: Number(exit.market_price), quantity: Number(exit.quantity), online_fee_pct: Number(exit.online_fee_pct), shipping_cost: Number(exit.shipping_cost), lgs_trade_pct: Number(exit.lgs_trade_pct), promo_discount_pct: Number(exit.promo_discount_pct) }) });
      const result = await response.json(); if (!response.ok) throw new Error(result.detail || "Could not calculate exit.");
      setQuote(result);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not calculate exit."); }
    finally { setBusy(false); }
  }

  return <main className="page-shell">
    <header className="dashboard-header"><a className="brand" href="/"><img className="brand-mark" src="/vectra-mark.svg" alt=""/><span>VECTRA OPTIMA</span></a><nav className="nav"><a href="/">Buy / Sell signals</a><a href="/collection">My collection</a><a href="/decks">My decks</a><a href="/portfolio" aria-current="page">Speculation portfolio</a></nav></header>
    <section className="dashboard-section">
      <div className="dashboard-section-head"><div><span className="eyebrow">CAPITAL COMPOUNDING</span><h1>Speculation portfolio</h1><p className="helper-text">Track every acquisition lot, preserve cost basis, and compare cash exits with deferred store-credit purchasing power.</p></div></div>
      {error ? <p role="alert" className="error-message">{error}</p> : null}
      <div className="collection-value-overview">
        <div className="collection-value-total"><span>Store credit balance</span><strong>{money(summary?.store_credit_balance)}</strong><label className="portfolio-checkbox"><input type="checkbox" checked={walletPromoEligible} onChange={e=>setWalletPromoEligible(e.target.checked)}/> 15% singles sale active and credit eligible</label><small>Available buying power: {money((summary?.store_credit_balance || 0) * (walletPromoEligible ? 1 / 0.85 : 1))} · not cash</small></div>
        <div className="collection-value-metric"><span>Open lots</span><strong>{summary?.open_lots ?? "—"}</strong></div>
        <div className="collection-value-metric"><span>Cards remaining</span><strong>{summary?.cards_remaining ?? "—"}</strong></div>
        <div className="collection-value-metric"><span>Original cash invested</span><strong>{money(summary?.original_cash_invested)}</strong></div><div className="collection-value-metric"><span>Priced inventory value</span><strong>{money(lots.reduce((total, lot) => total + (lot.market_value || 0), 0))}</strong></div><div className="collection-value-metric"><span>Priced unrealized market delta</span><strong>{money(lots.reduce((total, lot) => total + (lot.unrealized_market_delta || 0), 0))}</strong></div><div className="collection-value-metric"><span>Cash basis remaining</span><strong>{money(summary?.cash_basis_remaining)}</strong></div>
        <div className="collection-value-metric"><span>Credit basis remaining</span><strong>{money(summary?.credit_basis_remaining)}</strong></div><div className="collection-value-metric"><span>Net cash proceeds</span><strong>{money(summary?.realized_cash_proceeds)}</strong></div><div className="collection-value-metric"><span>Credit received</span><strong>{money(summary?.realized_credit_received)}</strong></div><div className="collection-value-metric"><span>Realized cash P&amp;L</span><strong>{money(summary?.realized_cash_pnl)}</strong></div><div className="collection-value-metric"><span>Realized credit delta · not cash</span><strong>{money(summary?.realized_credit_pnl)}</strong></div>
      </div>
      <form className="portfolio-credit-form" onSubmit={addCredit}><div><b>Record existing or externally received store credit</b><span>Use this for your starting balance or credit not generated by a Vectra trade-in.</span></div><input aria-label="Store credit amount" required type="number" min="0.01" step="0.01" value={creditAmount} onChange={e=>setCreditAmount(e.target.value)} placeholder="Amount ($)"/><input aria-label="Credit description" value={creditDescription} onChange={e=>setCreditDescription(e.target.value)} placeholder="Description"/><button className="secondary-button" disabled={busy}>Add credit</button></form>
      <div className="market-lanes-grid">
        <section className="market-lane"><div className="market-lane-heading"><div><h3>Record an acquisition</h3><p>Each purchase or trade-in lot keeps its own quantity, printing identity, and assigned basis.</p></div></div>
          <form className="portfolio-form" onSubmit={addLot}>
            <div className="portfolio-card-picker">
              <label>Search card<input required autoComplete="off" value={cardQuery} onChange={e=>{setCardQuery(e.target.value);setSelectedPrinting(null);setForm(current=>({...current,card_name:e.target.value,scryfall_id:"",set_code:""}));}} placeholder="Start typing a card name…"/></label>
              {cardSuggestions.length > 0 ? <div className="portfolio-card-suggestions" role="listbox">{cardSuggestions.map(name=><button type="button" key={name} onClick={()=>void chooseCard(name)}>{name}</button>)}</div> : null}
              {searchingCards ? <small>Searching cards…</small> : null}
              <label>Printing<select required value={selectedPrinting?.id || ""} disabled={!printings.length || loadingPrintings} onChange={e=>{const card=printings.find(item=>item.id===e.target.value);if(card)choosePrinting(card);}}>
                <option value="">{loadingPrintings ? "Loading printings…" : printings.length ? "Choose a printing" : "Search and select a card first"}</option>
                {printings.map(card=><option key={card.id} value={card.id}>{(card.set_name || card.set || "Unknown set")} · #{card.collector_number || "?"} · {(card.finishes || []).join("/")}</option>)}
              </select></label>
              {selectedPrinting ? <div className="portfolio-selected-printing">
                {selectedPrinting.image_uris?.small || selectedPrinting.card_faces?.[0]?.image_uris?.small ? <img src={selectedPrinting.image_uris?.small || selectedPrinting.card_faces?.[0]?.image_uris?.small} alt={selectedPrinting.name} /> : null}
                <div><b>{selectedPrinting.name}</b><small>{selectedPrinting.set_name} · {selectedPrinting.set?.toUpperCase()} · #{selectedPrinting.collector_number}</small><small>TCGplayer market: {money(Number(selectedPrinting.prices?.usd ?? selectedPrinting.prices?.usd_foil ?? 0) || null)}</small></div>
              </div> : null}
            </div>
            <label>Quantity<input type="number" min="1" max="10000" required value={form.quantity} onChange={e=>setForm({...form,quantity:e.target.value})}/></label>
            <label>Acquired with<select value={form.acquisition_type} onChange={e=>setForm({...form,acquisition_type:e.target.value})}><option value="cash">Cash</option><option value="store_credit">Store credit</option><option value="mixed">Cash + store credit</option><option value="trade">Card-for-card trade</option></select></label>
            <label>Cash basis ($)<input type="number" min="0" step="0.01" value={form.cash_basis} onChange={e=>setForm({...form,cash_basis:e.target.value})}/></label>
            <label>Credit basis ($)<input type="number" min="0" step="0.01" value={form.credit_basis} onChange={e=>setForm({...form,credit_basis:e.target.value})}/></label>
            <label>Finish<select value={form.finish} onChange={e=>setForm({...form,finish:e.target.value})}>{(selectedPrinting?.finishes || ["nonfoil","foil","etched"]).map((finish:string)=><option key={finish} value={finish}>{finish === "nonfoil" ? "Nonfoil" : finish === "foil" ? "Foil" : "Etched"}</option>)}</select></label>
            <label>Notes<input value={form.notes} onChange={e=>setForm({...form,notes:e.target.value})}/></label>
            <button className="primary-button" disabled={busy || !selectedPrinting}>Save acquisition lot</button>
          </form>
        </section>
        <section className="market-lane"><div className="market-lane-heading"><div><h3>Exit optimizer</h3><p>Compare estimated online proceeds with LGS credit and its future sale purchasing power.</p></div></div>
          <form className="portfolio-form" onSubmit={calculateExit}>
            <label>Market price per card ($)<input required type="number" min="0.01" step="0.01" value={exit.market_price} onChange={e=>setExit({...exit,market_price:e.target.value})}/></label>
            <label>Quantity<input type="number" min="1" value={exit.quantity} onChange={e=>setExit({...exit,quantity:e.target.value})}/></label>
            <label>Online fees (%)<input type="number" min="0" max="100" step="0.1" value={exit.online_fee_pct} onChange={e=>setExit({...exit,online_fee_pct:e.target.value})}/></label>
            <label>Shipping total ($)<input type="number" min="0" step="0.01" value={exit.shipping_cost} onChange={e=>setExit({...exit,shipping_cost:e.target.value})}/></label>
            <label>LGS trade-in (%)<select value={exit.lgs_trade_pct} onChange={e=>setExit({...exit,lgs_trade_pct:e.target.value})}><option value="60">60% typical</option><option value="70">70% offer</option></select></label>
            <label className="portfolio-checkbox"><input type="checkbox" checked={exit.promo_eligible} onChange={e=>setExit({...exit,promo_eligible:e.target.checked})}/> 15% singles promotion is active and eligible</label>
            <button className="primary-button" disabled={busy}>Compare exits</button>
          </form>
          {quote ? <div className="portfolio-quote"><div><span>Online estimated cash</span><b>{money(quote.online_net_cash)}</b></div><div><span>LGS store credit</span><b>{money(quote.lgs_store_credit)}</b></div><div><span>Credit purchasing power</span><b>{money(quote.credit_buying_power)}</b></div><div><span>Cash less credit purchasing power</span><b>{money(quote.online_minus_credit_buying_power)}</b></div><p>Credit purchasing power is not cash. Promotion value applies only when eligibility is confirmed. Adjust online fees and shipping to match your actual selling channel.</p></div> : null}
        </section>
      </div>
      <section className="market-lane"><div className="market-lane-heading"><div><h3>Sell signals on owned positions</h3><p>Market-wide sell-on-spike research matched to your exact linked printings.</p></div><span>{sellSignals.filter(signal=>lots.some(lot=>lot.scryfall_id && lot.scryfall_id===signal.printing_id)).length} matched</span></div>
        {sellSignals.filter(signal=>lots.some(lot=>lot.scryfall_id && lot.scryfall_id===signal.printing_id)).length ? <div className="portfolio-lots">{sellSignals.filter(signal=>lots.some(lot=>lot.scryfall_id && lot.scryfall_id===signal.printing_id)).map(signal=><article key={signal.printing_id}><div><b>{signal.name}</b><small>{signal.spike_exit_status || "Sell candidate"}</small></div><strong>{money(signal.latest_price)}</strong><span>Exit score {signal.spike_exit_score == null ? "—" : signal.spike_exit_score.toFixed(1)}</span><small>{signal.spike_exit_reason || "Review current demand, liquidity, and exit value."}</small></article>)}</div> : <p className="helper-text">No current spike-exit signal matches a linked printing in your portfolio. Unlinked lots cannot be matched reliably yet.</p>}
      </section>
      <section className="market-lane"><div className="market-lane-heading"><div><h3>Acquisition lots</h3><p>Positions are tracked by lot so separate entry prices are not blended away.</p></div><span>{lots.length} lots</span></div>
        {lots.length ? <div className="portfolio-lots">{lots.map(lot=><article key={lot.lot_id}><div><b>{lot.card_name}</b><small>{lot.set_code || "Set unknown"} · {lot.finish} · {(lot.acquisition_type || "acquisition").replaceAll("_"," ")}</small></div><strong>{lot.quantity} copies</strong><span>Market value {money(lot.market_value)} · Price {money(lot.market_price)} · Basis {money((lot.cash_basis_remaining || 0)+(lot.credit_basis_remaining || 0))}</span><small>{lot.price_status === "priced" ? "Price as of " + lot.price_as_of : "No linked printing price"} · Market delta {money(lot.unrealized_market_delta)}</small><div className="portfolio-lot-actions"><button type="button" className="secondary-button" disabled={busy || !lot.quantity} onClick={()=>void recordExit(lot,"online_sale")}>Record online sale</button><button type="button" className="secondary-button" disabled={busy || !lot.quantity} onClick={()=>void recordExit(lot,"trade_in")}>Record LGS trade-in</button><button type="button" className="secondary-button" disabled={busy || !lot.quantity} onClick={()=>void recordDirectTrade(lot)}>Trade for cards</button></div></article>)}</div> : <p className="helper-text">No acquisition lots recorded yet. Add your first speculation to begin tracking its full lifecycle.</p>}
      </section>
      <div className="market-lanes-grid">
        <section className="market-lane"><div className="market-lane-heading"><div><h3>Transaction history</h3><p>Acquisitions and exits, with cash and credit recorded separately.</p></div></div>
          {transactions.length ? <div className="portfolio-lots">{transactions.map(row=><article key={row.id}><div><b>{row.card_name}</b><small>{row.type.replaceAll("_"," ")} · {row.quantity} cards</small></div><span>Cash {money(row.cash_amount)} · Credit {money(row.credit_amount)} · Market {money(row.market_value)}</span><small>Fees {money(row.fee_amount)} · Basis {money((row.basis_cash || 0)+(row.basis_credit || 0))} · {new Date(row.occurred_at).toLocaleString()}</small></article>)}</div> : <p className="helper-text">No transactions recorded yet.</p>}
        </section>
        <section className="market-lane"><div className="market-lane-heading"><div><h3>Store-credit ledger</h3><p>Credit received and spent. The current balance is the sum of this ledger.</p></div></div>
          {creditLedger.length ? <div className="portfolio-lots">{creditLedger.map(row=><article key={row.id}><div><b>{row.description}</b><small>{row.type}</small></div><strong>{money(row.amount)}</strong><small>{new Date(row.occurred_at).toLocaleString()}</small></article>)}</div> : <p className="helper-text">No store-credit activity recorded yet.</p>}
        </section>
      </div>
      <p className="helper-text">{summary?.accounting_note || "Ledger accounting initializes when the API is connected."}</p>
    </section>
  </main>;
}
