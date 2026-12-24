"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import SiteNav from "../../site-nav";

type Printing = {
  id?: string;
  set_name?: string;
  set_code?: string;
  collector_number?: string;
  rarity?: string;
  released_at?: string;
  finishes?: string[];
  mana_cost?: string;
  cmc?: number;
  type_line?: string;
  color_identity?: string[];
  prices?: { usd?: string | null; usd_foil?: string | null; usd_etched?: string | null };
  image_uris?: { normal?: string };
  card_faces?: { image_uris?: { normal?: string } }[];
};
type Card = { name: string; quantity: number; printing?: Printing };
type Deck = { id: string; name: string; cardNames: string[]; allocations?: Record<string, number>; cards?: Card[]; sourceUrl?: string; format?: string; commander?: string };

const COLLECTION_KEY = "vectra-collection";
const DECKS_KEY = "vectra-decks";
const FORMATS = ["Commander", "Standard", "Pioneer", "Modern", "Legacy", "Vintage", "Pauper", "Historic", "Timeless", "Other"];
const COLOR_ORDER = ["W", "U", "B", "R", "G"];
const marketPriceOf = (printing?: Printing) => printing?.prices?.usd ?? printing?.prices?.usd_foil ?? printing?.prices?.usd_etched ?? null;
const imageOf = (card: Card) => card.printing?.image_uris?.normal || card.printing?.card_faces?.[0]?.image_uris?.normal || "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(card.name) + "&format=image&version=normal";

function normalizeDeckRecords(rawDecks: any[], ownedCards: Card[]): Deck[] {
  const allocated = new Map<string, number>();
  return rawDecks.filter((deck: any) => deck && typeof deck.id === "string" && typeof deck.name === "string").map((deck: any) => {
    const legacyCards = Array.isArray(deck.cards) ? deck.cards.filter((card: any) => card && typeof card.name === "string") : [];
    const legacyNames = Array.isArray(deck.cardNames) ? deck.cardNames.filter((name: any) => typeof name === "string") : [];
    const requested = deck.allocations && typeof deck.allocations === "object"
      ? deck.allocations
      : Object.fromEntries(legacyCards.length
        ? legacyCards.map((card: any) => [card.name, Math.max(1, Number(card.quantity) || 1)])
        : legacyNames.map((name: string) => [name, 1]));
    const allocations: Record<string, number> = {};
    for (const [name, rawQuantity] of Object.entries(requested)) {
      const owned = ownedCards.find((card) => card.name === name);
      const remaining = Math.max(0, (owned?.quantity || 0) - (allocated.get(name) || 0));
      const quantity = Math.min(remaining, Math.max(0, Math.floor(Number(rawQuantity) || 0)));
      if (quantity > 0) {
        allocations[name] = quantity;
        allocated.set(name, (allocated.get(name) || 0) + quantity);
      }
    }
    return {
      id: deck.id,
      name: deck.name,
      cardNames: Object.keys(allocations),
      allocations,
      sourceUrl: typeof deck.sourceUrl === "string" ? deck.sourceUrl : undefined,
      format: typeof deck.format === "string" ? deck.format : "Commander",
      commander: typeof deck.commander === "string" ? deck.commander : undefined,
    };
  });
}

export default function DecksPage() {
  const [cards, setCards] = useState<Card[]>([]);
  const [decks, setDecks] = useState<Deck[]>([]);
  const [ready, setReady] = useState(false);
  const params = useParams<{id:string}>();
  const [search, setSearch] = useState("");
  const activeId = params.id;
  const [message, setMessage] = useState("");
  const [pricesLoading, setPricesLoading] = useState(false);
  const [priceRefreshAt, setPriceRefreshAt] = useState("");
  const [deckSort, setDeckSort] = useState("name");
  const [deckView, setDeckView] = useState<"grid" | "list">("grid");
  const [selectedCard, setSelectedCard] = useState<Card | null>(null);
  const [availablePrintings, setAvailablePrintings] = useState<Printing[]>([]);
  const [pendingDeckPrinting, setPendingDeckPrinting] = useState<Printing | null>(null);
  const [printingsLoading, setPrintingsLoading] = useState(false);

  useEffect(() => {
    if (!selectedCard) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const closeOnEscape = (event: KeyboardEvent) => { if (event.key === "Escape") setSelectedCard(null); };
    window.addEventListener("keydown", closeOnEscape);
    return () => { document.body.style.overflow = previousOverflow; window.removeEventListener("keydown", closeOnEscape); };
  }, [selectedCard]);

  useEffect(() => {
    let ownedCards: Card[] = [];
    try {
      const rawCards = localStorage.getItem(COLLECTION_KEY);
      const parsedCards = rawCards ? JSON.parse(rawCards) : [];
      if (Array.isArray(parsedCards)) {
        ownedCards = parsedCards.filter((card: any) => card && typeof card.name === "string").map((card: any) => ({
          name: card.name,
          quantity: Number(card.quantity) > 0 ? Number(card.quantity) : 1,
          printing: card.printing && typeof card.printing === "object" ? card.printing : undefined,
        }));
        setCards(ownedCards);
      }
    } catch { localStorage.removeItem(COLLECTION_KEY); }
    try {
      const rawDecks = localStorage.getItem(DECKS_KEY);
      const parsedDecks = rawDecks ? JSON.parse(rawDecks) : [];
      if (Array.isArray(parsedDecks)) setDecks(normalizeDeckRecords(parsedDecks, ownedCards));
    } catch { localStorage.removeItem(DECKS_KEY); }
    setReady(true);
  }, []);

  useEffect(() => {
    if (ready) localStorage.setItem(DECKS_KEY, JSON.stringify(decks.map(({ cards: _legacyCards, ...deck }) => ({ ...deck, cardNames: Object.keys(deck.allocations || {}) }))));
  }, [decks, ready]);

  useEffect(() => {
    if (ready) localStorage.setItem(COLLECTION_KEY, JSON.stringify(cards));
  }, [cards, ready]);




  useEffect(() => {
    if (!selectedCard) { setAvailablePrintings([]); return; }
    let cancelled = false;
    setPrintingsLoading(true);
    fetch("/api/scryfall/printings?name=" + encodeURIComponent(selectedCard.name))
      .then(async (response) => {
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Could not load printings.");
        return Array.isArray(result.printings) ? result.printings as Printing[] : [];
      })
      .then((rows) => { if (!cancelled) setAvailablePrintings(rows); })
      .catch((error) => { if (!cancelled) setMessage(error instanceof Error ? error.message : "Could not load printings."); })
      .finally(() => { if (!cancelled) setPrintingsLoading(false); });
    return () => { cancelled = true; };
  }, [selectedCard?.name]);

  function chooseDeckPrinting(printing: Printing) {
    setPendingDeckPrinting(printing);
  }
  function saveDeckPrinting() {
    if (!activeId || !selectedCard || !pendingDeckPrinting) return;
    const printing = pendingDeckPrinting;
    setCards((current) => current.map((card) => card.name === selectedCard.name ? { ...card, printing } : card));
    setSelectedCard({ ...selectedCard, printing });
    setPendingDeckPrinting(null);
    setMessage("Saved " + selectedCard.name + " as " + (printing.set_name || "the selected printing") + " in this deck.");
  }

  const activeDeck = decks.find((deck) => deck.id === activeId);
  const deckCards = useMemo(() => Object.entries(activeDeck?.allocations || {}).flatMap(([name, quantity]) => { const owned = cards.find((card) => card.name === name); return owned && Number(quantity) > 0 ? [{ ...owned, quantity: Number(quantity) }] : []; }), [cards, activeDeck]);
  const sortedDeckCards = useMemo(() => [...deckCards].sort((a,b) => {
    if (deckSort === "price-high") return Number(marketPriceOf(b.printing) || 0) - Number(marketPriceOf(a.printing) || 0);
    if (deckSort === "price-low") return Number(marketPriceOf(a.printing) || 0) - Number(marketPriceOf(b.printing) || 0);
    if (deckSort === "mana") return Number(a.printing?.cmc ?? 99) - Number(b.printing?.cmc ?? 99) || a.name.localeCompare(b.name);
    if (deckSort === "quantity") return b.quantity - a.quantity || a.name.localeCompare(b.name);
    if (deckSort === "type") return (a.printing?.type_line || "ZZZ").localeCompare(b.printing?.type_line || "ZZZ") || a.name.localeCompare(b.name);
    return a.name.localeCompare(b.name);
  }), [deckCards, deckSort]);
  const availableCards = useMemo(() => {
    const term = search.trim().toLowerCase();
    const allocated = new Map<string, number>();
    for (const deck of decks) for (const [name, quantity] of Object.entries(deck.allocations || {})) allocated.set(name, (allocated.get(name) || 0) + Number(quantity));
    return cards.filter((card) => card.quantity > (allocated.get(card.name) || 0) && (!term || card.name.toLowerCase().includes(term))).slice(0, 30);
  }, [cards, decks, search]);
  const deckValue = deckCards.reduce((sum, card) => sum + Number(marketPriceOf(card.printing) || 0) * card.quantity, 0);
  const unpricedCards = deckCards.filter((card) => !marketPriceOf(card.printing)).length;
  const missingCardData = deckCards.filter((card) => !card.printing).length;
  const deckSize = deckCards.reduce((sum, card) => sum + card.quantity, 0);
  const manaCurve = Array.from({length:8}, (_, value) => ({
    label: value === 7 ? "7+" : String(value),
    count: deckCards.reduce((sum, card) => sum + (Number.isFinite(card.printing?.cmc) && Math.floor(card.printing!.cmc as number) === value ? card.quantity : value === 7 && Number(card.printing?.cmc) >= 7 ? card.quantity : 0), 0)
  }));
  const typeBreakdown = [
    {label:"Creatures",match:(line:string)=>line.includes("creature")},
    {label:"Instants",match:(line:string)=>line.includes("instant")},
    {label:"Sorceries",match:(line:string)=>line.includes("sorcery")},
    {label:"Artifacts",match:(line:string)=>line.includes("artifact")},
    {label:"Enchantments",match:(line:string)=>line.includes("enchantment")},
    {label:"Planeswalkers",match:(line:string)=>line.includes("planeswalker")},
    {label:"Lands",match:(line:string)=>line.includes("land")}
  ].map((type)=>({...type,count:deckCards.filter((card)=>type.match((card.printing?.type_line || "").toLowerCase())).reduce((sum,card)=>sum+card.quantity,0)})).filter((type)=>type.count>0);
  const deckColors = COLOR_ORDER.filter((color)=>deckCards.some((card)=>card.printing?.color_identity?.includes(color)));
  const selectedFormat = activeDeck?.format || "Commander";

  async function refreshActiveDeckPrices() {
    if (!activeDeck || pricesLoading) return;
    setPricesLoading(true);
    setMessage("Refreshing TCGplayer-reported market prices…");
    try {
      const ids = deckCards.map((card) => card.printing?.id).filter((id): id is string => !!id);
      const names = deckCards.map((card) => card.name);
      const response = await fetch("/api/scryfall/collection", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids, names }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Market price refresh failed.");
      const rows = Array.isArray(result.cards) ? result.cards as Printing[] : [];
      const byId = new Map(rows.filter((printing) => printing?.id).map((printing) => [printing.id, printing]));
      const byCardName = new Map(rows.filter((printing: any) => printing?.name).map((printing: any) => [printing.name, printing]));
      const hasMarketPrice = (printing?: Printing) => printing?.prices?.usd != null || printing?.prices?.usd_foil != null || printing?.prices?.usd_etched != null;
      const updateCard = (card: Card): Card => {
        const exactPrinting = card.printing?.id ? byId.get(card.printing.id) : undefined;
        const namedFallback = byCardName.get(card.name);
        return { ...card, printing: exactPrinting || namedFallback || card.printing };
      };
      setCards((current) => current.map(updateCard));

      setPriceRefreshAt(new Date().toLocaleString());
      setMessage("Updated market data for " + rows.length + " cards. Historical daily sampling is recorded on the collection page.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Market price refresh failed.");
    } finally { setPricesLoading(false); }
  }
  function addCard(cardName: string) {
    if (!activeId) return;
    const owned = cards.find((card) => card.name === cardName);
    const allocated = decks.reduce((sum, deck) => sum + Number(deck.allocations?.[cardName] || 0), 0);
    if (!owned || allocated >= owned.quantity) { setMessage("All owned copies of " + cardName + " are already allocated."); return; }
    setDecks((current) => current.map((deck) => deck.id === activeId ? { ...deck, allocations: { ...deck.allocations, [cardName]: Number(deck.allocations?.[cardName] || 0) + 1 }, cardNames: [...new Set([...deck.cardNames, cardName])] } : deck));
    setMessage("Allocated one owned copy of " + cardName + " to this deck.");
  }
  function removeCard(cardName: string) {
    if (!activeId) return;
    setDecks((current) => current.map((deck) => { if (deck.id !== activeId) return deck; const allocations = { ...(deck.allocations || {}) }; const remaining = Number(allocations[cardName] || 0) - 1; if (remaining > 0) allocations[cardName] = remaining; else delete allocations[cardName]; return { ...deck, allocations, cardNames: Object.keys(allocations) }; }));
  }
  function deleteDeck() {
    if (!activeDeck || !window.confirm("Delete " + activeDeck.name + "? Your collection cards will not be deleted.")) return;
    setDecks((current) => current.filter((deck) => deck.id !== activeId));
    window.location.href = "/decks";
  }

  return (
    <main className="shell">
      <SiteNav status="Deck builder" />
      <section className="hero"><a className="back-link" href="/decks">← All decks</a><div className="eyebrow">Deck workspace</div><h1>{activeDeck?.name || "Loading deck…"}</h1><p className="sub">Manage your cards, inspect printings, and track your deck's market value.</p></section>
      <div className="deck-detail-layout">
        <section className="deck-workspace">
          {!ready ? <p className="small">Loading deck…</p> : !activeDeck ? <div className="deck-empty"><div className="empty-icon">V</div><h2>Deck not found</h2><a className="scryfall-link" href="/decks">Return to My decks →</a></div> : <>
            <div className="deck-workspace-head"><div><div className="eyebrow">Deck overview / builder</div><h2>{activeDeck.name}</h2><p className="small">{deckCards.length} unique cards · {deckSize} total cards · TCGplayer Market Price total ${deckValue.toFixed(2)} · {unpricedCards} without market price · {missingCardData} without card metadata</p>{activeDeck.sourceUrl && <p className="small">Imported from <a className="scryfall-link" href={activeDeck.sourceUrl} target="_blank" rel="noreferrer">Moxfield ↗</a></p>}<p className="small">{pricesLoading ? "Refreshing TCGplayer market data…" : priceRefreshAt ? "Price data checked " + priceRefreshAt : "Price source: TCGplayer market data via Scryfall. Some printings have no listed market price."}</p></div><div className="deck-head-actions"><button type="button" className="text-button" disabled={pricesLoading} onClick={refreshActiveDeckPrices}>Refresh market prices</button><button type="button" className="text-button" onClick={deleteDeck}>Delete deck</button></div></div>
            <section className="deck-insights">
              <div className="deck-settings">
                <label className="control-field"><span>Format</span><select value={selectedFormat} onChange={(event)=>setDecks((current)=>current.map((deck)=>deck.id===activeId?{...deck,format:event.target.value}:deck))}>{FORMATS.map((format)=><option key={format} value={format}>{format}</option>)}</select></label>
                <label className="control-field"><span>Commander / featured card</span><select value={activeDeck.commander || ""} onChange={(event)=>setDecks((current)=>current.map((deck)=>deck.id===activeId?{...deck,commander:event.target.value || undefined}:deck))}><option value="">Not selected</option>{deckCards.map((card)=><option key={card.name} value={card.name}>{card.name}</option>)}</select></label>
              </div>
              <div className="deck-stat-grid">
                <div className="deck-stat"><small>Deck size</small><strong>{deckSize}</strong><span>cards including copies</span></div>
                <div className="deck-stat"><small>Average mana value</small><strong>{deckSize ? (deckCards.reduce((sum,card)=>sum+(Number(card.printing?.cmc)||0)*card.quantity,0)/deckSize).toFixed(2) : "—"}</strong><span>based on card metadata</span></div>
                <div className="deck-stat"><small>Color identity</small><strong className="deck-color-identity">{deckColors.length ? deckColors.join(" · ") : "—"}</strong><span>W · U · B · R · G</span></div>
                <div className="deck-stat"><small>TCGplayer Market</small><strong>${deckValue.toFixed(2)}</strong><span>estimated total</span></div>
              </div>
              <div className="deck-analysis-grid">
                <section className="deck-analysis-panel"><h3>Mana curve</h3><div className="mana-curve">{manaCurve.map((point)=><div className="mana-column" key={point.label}><span className="mana-count">{point.count || ""}</span><div className="mana-track"><div className="mana-bar" style={{height: (point.count ? Math.max(5,point.count/Math.max(1,...manaCurve.map((item)=>item.count))*100) : 0) + "%"}} /></div><small>{point.label}</small></div>)}</div><p className="small">Mana value · counts include card quantities</p></section>
                <section className="deck-analysis-panel"><h3>Card type breakdown</h3>{typeBreakdown.length ? <div className="type-breakdown">{typeBreakdown.map((type)=><div className="type-row" key={type.label}><span>{type.label}</span><div className="type-track"><div className="type-fill" style={{width:(type.count/Math.max(1,deckSize)*100)+"%"}} /></div><b>{type.count}</b></div>)}</div> : <p className="small">Card type details will appear as metadata loads.</p>}</section>
              </div>
              <p className="deck-analysis-note">These are organizational statistics, not a rules or format legality check. Imported lists may contain cards outside the selected format.</p>
            </section>
            <div className="deck-add-panel"><label className="control-field"><span>Search collection to add cards</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search your collection…" /></label>
              {cards.length === 0 ? <p className="small">Import your cards first on the <a className="scryfall-link" href="/collection">My collection</a> page.</p> : availableCards.length ? <div className="deck-add-results">{availableCards.map((card) => <div className="deck-add-row" key={card.name}><img src={imageOf(card)} alt="" loading="lazy"/><span><b>{card.name}</b><small>Owned: {card.quantity} · {card.printing?.set_name || "Set unavailable"}</small></span><button type="button" className="text-button" onClick={() => addCard(card.name)}>Add</button></div>)}</div> : <p className="small">{search ? "No matching cards available to add." : "No unallocated collection copies match this search."}</p>}
            </div>
            <div className="deck-view-toolbar"><div><strong>Deck cards</strong><span>{deckCards.length} unique · {deckSize} total</span></div><div className="deck-view-controls"><label className="control-field"><span>Sort by</span><select value={deckSort} onChange={(event)=>setDeckSort(event.target.value)}><option value="name">Card name</option><option value="mana">Mana value</option><option value="type">Card type</option><option value="price-high">Price: high to low</option><option value="price-low">Price: low to high</option><option value="quantity">Quantity</option></select></label><div className="deck-view-toggle" aria-label="Card view"><button type="button" className={deckView === "grid" ? "active" : ""} onClick={()=>setDeckView("grid")}>Gallery</button><button type="button" className={deckView === "list" ? "active" : ""} onClick={()=>setDeckView("list")}>List</button></div></div></div><div className={deckView === "grid" ? "deck-card-grid" : "deck-card-list"}>{sortedDeckCards.map((card) => <article className={deckView === "grid" ? "deck-card" : "deck-card-row"} key={card.name}><button type="button" className="deck-card-preview" onClick={()=>{setSelectedCard(card);setPendingDeckPrinting(card.printing || null);}} aria-label={"View "+card.name}><img src={imageOf(card)} alt={card.name} loading="lazy"/></button><div className="deck-card-info"><b>{card.name}</b><small>×{card.quantity} · {card.printing?.type_line || "Type unavailable"} · {card.printing?.set_name || "Set unavailable"}</small><small>{card.printing?.cmc !== undefined ? "MV "+card.printing.cmc : "MV unavailable"} · {marketPriceOf(card.printing) ? "$"+Number(marketPriceOf(card.printing)).toFixed(2) : "Price unavailable"}</small></div><button type="button" className="text-button" onClick={() => removeCard(card.name)}>Remove</button></article>)}{deckCards.length === 0 && <p className="small">This deck is empty. Search your collection above and add cards to get started.</p>}</div>
            {selectedCard && <div className="modal-backdrop" role="presentation" onClick={()=>setSelectedCard(null)}><section className="deck-card-viewer" role="dialog" aria-modal="true" aria-label={selectedCard.name} onClick={(event)=>event.stopPropagation()}><button type="button" className="modal-close" onClick={()=>setSelectedCard(null)} aria-label="Close card viewer">×</button><img className="deck-viewer-art" src={imageOf(selectedCard)} alt={selectedCard.name}/><div className="deck-viewer-details"><div className="eyebrow">Card details</div><h2>{selectedCard.name}</h2><p className="small">{selectedCard.printing?.type_line || "Type unavailable"}</p><p className="small">{selectedCard.printing?.mana_cost || "Mana cost unavailable"} · Mana value {selectedCard.printing?.cmc ?? "—"}</p><p className="small">{selectedCard.printing?.set_name || "Set unavailable"}</p><div className="price-list"><span>Market price <b>{marketPriceOf(selectedCard.printing) ? "$"+Number(marketPriceOf(selectedCard.printing)).toFixed(2) : "Unavailable for this printing"}</b></span><span>Quantity <b>×{selectedCard.quantity}</b></span></div><div className="printing-list-head"><h3>Choose owned version for this deck</h3><span>{printingsLoading ? "Loading…" : availablePrintings.length + " printings"}</span></div><p className="small">This updates the owned collection printing, so every deck using these copies shows the same version and market value.</p><div className="printing-list">{availablePrintings.map((printing) => <button type="button" className={"printing-option" + ((pendingDeckPrinting?.id || selectedCard.printing?.id) === printing.id ? " active" : "")} key={printing.id} onClick={() => chooseDeckPrinting(printing)}><img src={printing.image_uris?.normal || printing.card_faces?.[0]?.image_uris?.normal || imageOf(selectedCard)} alt="" loading="lazy"/><span><b>{printing.set_name || "Unknown set"}</b><small>{printing.released_at || "Release date n/a"} · #{printing.collector_number || "—"} · {printing.rarity || "—"}{printing.finishes?.includes("foil") ? " · Foil" : ""}</small></span><strong>{printing.prices?.usd || printing.prices?.usd_foil || printing.prices?.usd_etched ? "$"+(printing.prices.usd || printing.prices.usd_foil || printing.prices.usd_etched) : "—"}</strong></button>)}</div><button type="button" className="primary-button" disabled={!pendingDeckPrinting || pendingDeckPrinting.id===selectedCard.printing?.id} onClick={saveDeckPrinting}>Save selected printing</button><div className="card-viewer-bottom-actions"><button type="button" className="card-viewer-bottom-close" onClick={()=>setSelectedCard(null)}>Close</button></div></div></section></div>}
          </>}
        </section>
      </div>
      <footer className="notice">Decks are saved in this browser alongside your collection. Cards removed from a deck remain in your collection.</footer>
    </main>
  );
}
