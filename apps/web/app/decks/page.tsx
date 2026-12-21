"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";

type Printing = {
  id?: string;
  set_name?: string;
  mana_cost?: string;
  cmc?: number;
  type_line?: string;
  color_identity?: string[];
  prices?: { usd?: string | null; usd_foil?: string | null };
  image_uris?: { normal?: string };
  card_faces?: { image_uris?: { normal?: string } }[];
};
type Card = { name: string; quantity: number; printing?: Printing };
type Deck = { id: string; name: string; cardNames: string[]; cards?: Card[]; sourceUrl?: string; format?: string; commander?: string };

const COLLECTION_KEY = "vectra-collection";
const DECKS_KEY = "vectra-decks";
const FORMATS = ["Commander", "Standard", "Pioneer", "Modern", "Legacy", "Vintage", "Pauper", "Historic", "Timeless", "Other"];
const COLOR_ORDER = ["W", "U", "B", "R", "G"];
const imageOf = (card: Card) => card.printing?.image_uris?.normal || card.printing?.card_faces?.[0]?.image_uris?.normal || "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(card.name) + "&format=image&version=normal";

export default function DecksPage() {
  const [cards, setCards] = useState<Card[]>([]);
  const [decks, setDecks] = useState<Deck[]>([]);
  const [ready, setReady] = useState(false);
  const [name, setName] = useState("");
  const [search, setSearch] = useState("");
  const [activeId, setActiveId] = useState("");
  const [message, setMessage] = useState("");
  const [pricesLoading, setPricesLoading] = useState(false);
  const [priceRefreshAt, setPriceRefreshAt] = useState("");
  const [priceLookupAttempted, setPriceLookupAttempted] = useState<string[]>([]);
  const [moxfieldUrl, setMoxfieldUrl] = useState("");
  const [importingDeck, setImportingDeck] = useState(false);
  const [deckSort, setDeckSort] = useState("name");
  const [deckView, setDeckView] = useState<"grid" | "list">("grid");
  const [selectedCard, setSelectedCard] = useState<Card | null>(null);

  useEffect(() => {
    try {
      const rawCards = localStorage.getItem(COLLECTION_KEY);
      const parsedCards = rawCards ? JSON.parse(rawCards) : [];
      if (Array.isArray(parsedCards)) setCards(parsedCards.filter((c: any) => c && typeof c.name === "string").map((c: any) => ({name:c.name,quantity:Number(c.quantity) > 0 ? Number(c.quantity) : 1,printing:c.printing && typeof c.printing === "object" ? c.printing : undefined})));
    } catch { localStorage.removeItem(COLLECTION_KEY); }
    try {
      const rawDecks = localStorage.getItem(DECKS_KEY);
      const parsedDecks = rawDecks ? JSON.parse(rawDecks) : [];
      if (Array.isArray(parsedDecks)) setDecks(parsedDecks.filter((d: any) => d && typeof d.id === "string" && typeof d.name === "string").map((d: any) => ({id:d.id,name:d.name,cardNames:Array.isArray(d.cardNames) ? d.cardNames.filter((n: any) => typeof n === "string") : [],cards:Array.isArray(d.cards) ? d.cards.filter((c: any) => c && typeof c.name === "string").map((c: any) => ({name:c.name,quantity:Number(c.quantity) > 0 ? Number(c.quantity) : 1,printing:c.printing && typeof c.printing === "object" ? c.printing : undefined})) : undefined,sourceUrl:typeof d.sourceUrl === "string" ? d.sourceUrl : undefined,format:typeof d.format === "string" ? d.format : "Commander",commander:typeof d.commander === "string" ? d.commander : undefined})));
    } catch { localStorage.removeItem(DECKS_KEY); }
    setReady(true);
  }, []);

  useEffect(() => {
    if (ready) localStorage.setItem(DECKS_KEY, JSON.stringify(decks));
  }, [decks, ready]);

  useEffect(() => {
    if (!ready) return;
    const pending = decks.filter((deck) => deck.cards?.length && !priceLookupAttempted.includes(deck.id) && deck.cards.some((card) => !card.printing || (!card.printing.prices?.usd && !card.printing.prices?.usd_foil)));
    if (!pending.length) return;
    let cancelled = false;
    setPriceLookupAttempted((current) => [...current, ...pending.map((deck) => deck.id)]);
    (async () => {
      for (const deck of pending) {
        try {
          const missing = (deck.cards || []).filter((card) => !card.printing || (!card.printing.prices?.usd && !card.printing.prices?.usd_foil)).map((card) => card.name);
          const response = await fetch("/api/scryfall/collection", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({names:missing})});
          const result = await response.json();
          if (!response.ok) throw new Error(result.error || "Scryfall lookup failed.");
          const rows = Array.isArray(result.cards) ? result.cards : [];
          const byName = new Map(rows.filter((p: any) => p && typeof p.name === "string").map((p: any) => [p.name.trim().toLowerCase(), p]));
          if (!cancelled) {
            setDecks((current) => current.map((item) => item.id === deck.id ? {...item,cards:item.cards?.map((card) => ({...card,printing:(byName.get(card.name.trim().toLowerCase()) as Printing | undefined)?.prices?.usd || (byName.get(card.name.trim().toLowerCase()) as Printing | undefined)?.prices?.usd_foil ? byName.get(card.name.trim().toLowerCase()) as Printing : card.printing || byName.get(card.name.trim().toLowerCase()) as Printing | undefined}))} : item));
            setMessage("Loaded card details for " + deck.name + ". Cards without a listed TCGplayer market price will remain marked unavailable.");
          }
        } catch (error) {
          if (!cancelled) setMessage(error instanceof Error ? error.message : "Could not load deck prices.");
        }
      }
    })();
    return () => { cancelled = true; };
  }, [ready, decks, priceLookupAttempted]);

  useEffect(() => {
    if (!activeId && decks.length) setActiveId(decks[0].id);
    if (activeId && !decks.some((deck) => deck.id === activeId)) setActiveId(decks[0]?.id || "");
  }, [decks, activeId]);

  const activeDeck = decks.find((deck) => deck.id === activeId);
  const deckCards = useMemo(() => activeDeck?.cards?.length ? activeDeck.cards.map((entry) => { const owned = cards.find((card) => card.name === entry.name); return {...entry, printing:entry.printing || owned?.printing}; }) : cards.filter((card) => activeDeck?.cardNames.includes(card.name)), [cards, activeDeck]);
  const sortedDeckCards = useMemo(() => [...deckCards].sort((a,b) => {
    if (deckSort === "price-high") return Number(b.printing?.prices?.usd || b.printing?.prices?.usd_foil || 0) - Number(a.printing?.prices?.usd || a.printing?.prices?.usd_foil || 0);
    if (deckSort === "price-low") return Number(a.printing?.prices?.usd || a.printing?.prices?.usd_foil || 0) - Number(b.printing?.prices?.usd || b.printing?.prices?.usd_foil || 0);
    if (deckSort === "mana") return Number(a.printing?.cmc ?? 99) - Number(b.printing?.cmc ?? 99) || a.name.localeCompare(b.name);
    if (deckSort === "quantity") return b.quantity - a.quantity || a.name.localeCompare(b.name);
    if (deckSort === "type") return (a.printing?.type_line || "ZZZ").localeCompare(b.printing?.type_line || "ZZZ") || a.name.localeCompare(b.name);
    return a.name.localeCompare(b.name);
  }), [deckCards, deckSort]);
  const availableCards = useMemo(() => {
    const term = search.trim().toLowerCase();
    return cards.filter((card) => !activeDeck?.cardNames.includes(card.name) && (!term || card.name.toLowerCase().includes(term))).slice(0, 30);
  }, [cards, activeDeck, search]);
  const deckValue = deckCards.reduce((sum, card) => sum + Number(card.printing?.prices?.usd || card.printing?.prices?.usd_foil || 0) * card.quantity, 0);
  const unpricedCards = deckCards.filter((card) => !card.printing?.prices?.usd && !card.printing?.prices?.usd_foil).length;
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
      const names = deckCards.filter((card) => !card.printing?.id).map((card) => card.name);
      const response = await fetch("/api/scryfall/collection", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids, names }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Market price refresh failed.");
      const rows = Array.isArray(result.cards) ? result.cards as Printing[] : [];
      const byId = new Map(rows.filter((printing) => printing?.id).map((printing) => [printing.id, printing]));
      const byCardName = new Map(rows.filter((printing: any) => printing?.name).map((printing: any) => [printing.name, printing]));
      const updateCard = (card: Card): Card => ({
        ...card,
        printing: (card.printing?.id ? byId.get(card.printing.id) : undefined) || byCardName.get(card.name) || card.printing,
      });
      setCards((current) => current.map(updateCard));
      setDecks((current) => current.map((deck) => deck.id === activeId ? { ...deck, cards: deck.cards?.map(updateCard) } : deck));
      setPriceRefreshAt(new Date().toLocaleString());
      setMessage("Updated market data for " + rows.length + " cards. Historical daily sampling is recorded on the collection page.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Market price refresh failed.");
    } finally { setPricesLoading(false); }
  }
  async function importMoxfieldDeck(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setImportingDeck(true); setMessage("Importing public Moxfield deck…");
    try {
      const response = await fetch("/api/moxfield/deck", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url:moxfieldUrl})});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Moxfield deck import failed.");
      const importedCards: Card[] = (Array.isArray(result.cards) ? result.cards : []).map((card: any) => ({name:card.name,quantity:Number(card.quantity) > 0 ? Number(card.quantity) : 1}));
      try {
        const metadataResponse = await fetch("/api/scryfall/collection", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({names:importedCards.map((card) => card.name)})});
        const metadata = await metadataResponse.json();
        if (metadataResponse.ok && Array.isArray(metadata.cards)) {
          const byName = new Map(metadata.cards.filter((p: any) => p && typeof p.name === "string").map((p: any) => [p.name,p]));
          importedCards.forEach((card) => { card.printing = byName.get(card.name) as Printing | undefined; });
        }
      } catch { /* Deck import remains usable without price metadata. */ }
      const deck = {id:"deck-"+Date.now().toString(36),name:result.name || "Imported Moxfield deck",cardNames:importedCards.map((card) => card.name),cards:importedCards,sourceUrl:moxfieldUrl.trim(),format:"Commander"};
      setDecks((current) => [...current,deck]); setActiveId(deck.id); setMoxfieldUrl("");
      setMessage("Imported " + result.totalUnique + " cards (" + result.totalCards + " total) from Moxfield.");
    } catch (error) { setMessage(error instanceof Error ? error.message : "Moxfield deck import failed."); }
    finally { setImportingDeck(false); }
  }

  function createDeck(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    if (decks.some((deck) => deck.name.toLowerCase() === trimmed.toLowerCase())) {
      setMessage("A deck or list with that name already exists.");
      return;
    }
    const deck: Deck = {id:"deck-" + Date.now().toString(36), name:trimmed, cardNames:[],format:"Commander"};
    setDecks((current) => [...current, deck]);
    setActiveId(deck.id);
    setName("");
    setMessage("Created " + trimmed + ".");
  }
  function addCard(cardName: string) {
    if (!activeId) return;
    setDecks((current) => current.map((deck) => deck.id === activeId ? {...deck,cardNames:[...new Set([...deck.cardNames,cardName])],cards:undefined} : deck));
    setMessage("Added " + cardName + ".");
  }
  function removeCard(cardName: string) {
    if (!activeId) return;
    setDecks((current) => current.map((deck) => deck.id === activeId ? {...deck,cardNames:deck.cardNames.filter((name) => name !== cardName),cards:deck.cards?.filter((card) => card.name !== cardName)} : deck));
  }
  function deleteDeck() {
    if (!activeDeck || !window.confirm("Delete " + activeDeck.name + "? Your collection cards will not be deleted.")) return;
    setDecks((current) => current.filter((deck) => deck.id !== activeId));
    setMessage("Deck deleted. Your collection is unchanged.");
  }

  return (
    <main className="shell">
      <header className="topbar">
        <a className="brand" href="/"><img className="brand-mark" src="/vectra-mark.svg" alt="" /><span>VECTRA</span></a>
        <nav className="nav"><a href="/">Dashboard</a><a href="/collection">My collection</a><a href="/decks" aria-current="page">My decks</a><a href="/#research">Research</a></nav>
        <span className="status">Deck builder</span>
      </header>
      <section className="hero"><div className="eyebrow">Build / organize / plan</div><h1>Your decks</h1><p className="sub">Create deck lists, organize cards from your collection, and keep each build separate without removing cards from your inventory.</p></section>

      <section className="deck-import-panel"><div><h2>Import a Moxfield deck</h2><p className="small">Paste a public Moxfield deck share link to add its card list to Vectra.</p></div><form className="deck-create-form" onSubmit={importMoxfieldDeck}><input aria-label="Moxfield deck URL" type="url" placeholder="https://www.moxfield.com/decks/…" value={moxfieldUrl} onChange={(event) => setMoxfieldUrl(event.target.value)} required/><button className="primary-button" type="submit" disabled={importingDeck}>{importingDeck ? "Importing…" : "Import decklist"}</button></form></section>
      <section className="deck-create-panel">
        <div><h2>Create a deck or list</h2><p className="small">Start a Commander build, a trade list, or any custom card group.</p></div>
        <form className="deck-create-form" onSubmit={createDeck}>
          <input aria-label="Deck name" value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Atraxa Superfriends" maxLength={60} required />
          <button className="primary-button" type="submit">+ Create deck</button>
        </form>
        {message && <p className="import-status" role="status">{message}</p>}
      </section>

      <div className="decks-layout">
        <aside className="deck-sidebar">
          <div className="deck-sidebar-title"><h2>My decks & lists</h2><span>{decks.length}</span></div>
          {decks.length === 0 ? <p className="small">You haven't created any decks yet.</p> : decks.map((deck) => <button type="button" key={deck.id} className={activeId === deck.id ? "deck-list-item active" : "deck-list-item"} onClick={() => {setActiveId(deck.id);setMessage("");}}><span>{deck.name}</span><small>{deck.cardNames.length} cards</small></button>)}
        </aside>

        <section className="deck-workspace">
          {!activeDeck ? <div className="deck-empty"><div className="empty-icon">V</div><h2>Create your first deck</h2><p className="sub">Use the form above to make a deck. Once created, you can add cards from your imported collection.</p><a className="scryfall-link" href="/collection">Go to my collection →</a></div> : <>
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
              {cards.length === 0 ? <p className="small">Import your cards first on the <a className="scryfall-link" href="/collection">My collection</a> page.</p> : availableCards.length ? <div className="deck-add-results">{availableCards.map((card) => <div className="deck-add-row" key={card.name}><img src={imageOf(card)} alt="" loading="lazy"/><span><b>{card.name}</b><small>Owned: {card.quantity} · {card.printing?.set_name || "Set unavailable"}</small></span><button type="button" className="text-button" onClick={() => addCard(card.name)}>Add</button></div>)}</div> : <p className="small">{search ? "No matching cards available to add." : "All collection cards are already in this deck."}</p>}
            </div>
            <div className="deck-view-toolbar"><div><strong>Deck cards</strong><span>{deckCards.length} unique · {deckSize} total</span></div><div className="deck-view-controls"><label className="control-field"><span>Sort by</span><select value={deckSort} onChange={(event)=>setDeckSort(event.target.value)}><option value="name">Card name</option><option value="mana">Mana value</option><option value="type">Card type</option><option value="price-high">Price: high to low</option><option value="price-low">Price: low to high</option><option value="quantity">Quantity</option></select></label><div className="deck-view-toggle" aria-label="Card view"><button type="button" className={deckView === "grid" ? "active" : ""} onClick={()=>setDeckView("grid")}>Gallery</button><button type="button" className={deckView === "list" ? "active" : ""} onClick={()=>setDeckView("list")}>List</button></div></div></div><div className={deckView === "grid" ? "deck-card-grid" : "deck-card-list"}>{sortedDeckCards.map((card) => <article className={deckView === "grid" ? "deck-card" : "deck-card-row"} key={card.name}><button type="button" className="deck-card-preview" onClick={()=>setSelectedCard(card)} aria-label={"View "+card.name}><img src={imageOf(card)} alt={card.name} loading="lazy"/></button><div className="deck-card-info"><b>{card.name}</b><small>×{card.quantity} · {card.printing?.type_line || "Type unavailable"} · {card.printing?.set_name || "Set unavailable"}</small><small>{card.printing?.cmc !== undefined ? "MV "+card.printing.cmc : "MV unavailable"} · {card.printing?.prices?.usd ? "$"+Number(card.printing.prices.usd).toFixed(2) : "Price unavailable"}</small></div><button type="button" className="text-button" onClick={() => removeCard(card.name)}>Remove</button></article>)}{deckCards.length === 0 && <p className="small">This deck is empty. Search your collection above and add cards to get started.</p>}</div>
            {selectedCard && <div className="modal-backdrop" role="presentation" onClick={()=>setSelectedCard(null)}><section className="deck-card-viewer" role="dialog" aria-modal="true" aria-label={selectedCard.name} onClick={(event)=>event.stopPropagation()}><button type="button" className="modal-close" onClick={()=>setSelectedCard(null)} aria-label="Close card viewer">×</button><img className="deck-viewer-art" src={imageOf(selectedCard)} alt={selectedCard.name}/><div className="deck-viewer-details"><div className="eyebrow">Card details</div><h2>{selectedCard.name}</h2><p className="small">{selectedCard.printing?.type_line || "Type unavailable"}</p><p className="small">{selectedCard.printing?.mana_cost || "Mana cost unavailable"} · Mana value {selectedCard.printing?.cmc ?? "—"}</p><p className="small">{selectedCard.printing?.set_name || "Set unavailable"}</p><div className="price-list"><span>Market price <b>{selectedCard.printing?.prices?.usd ? "$"+Number(selectedCard.printing.prices.usd).toFixed(2) : "Unavailable"}</b></span><span>Quantity <b>×{selectedCard.quantity}</b></span></div><button type="button" className="primary-button" onClick={()=>setSelectedCard(null)}>Back to deck</button></div></section></div>}
          </>}
        </section>
      </div>
      <footer className="notice">Moxfield imports are read-only snapshots; re-import to refresh them. Decks and lists are saved in this browser alongside your collection. Cards removed from a deck remain in your collection.</footer>
    </main>
  );
}
