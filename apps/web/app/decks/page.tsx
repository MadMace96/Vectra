"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";

type Printing = {
  set_name?: string;
  prices?: { usd?: string | null; usd_foil?: string | null };
  image_uris?: { normal?: string };
  card_faces?: { image_uris?: { normal?: string } }[];
};
type Card = { name: string; quantity: number; printing?: Printing };
type Deck = { id: string; name: string; cardNames: string[]; cards?: Card[]; sourceUrl?: string };

const COLLECTION_KEY = "vectra-collection";
const DECKS_KEY = "vectra-decks";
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
  const [priceLookupAttempted, setPriceLookupAttempted] = useState(false);
  const [priceRefreshAt, setPriceRefreshAt] = useState("");
  const [priceLookupAttempted, setPriceLookupAttempted] = useState<string[]>([]);
  const [moxfieldUrl, setMoxfieldUrl] = useState("");
  const [importingDeck, setImportingDeck] = useState(false);

  useEffect(() => {
    try {
      const rawCards = localStorage.getItem(COLLECTION_KEY);
      const parsedCards = rawCards ? JSON.parse(rawCards) : [];
      if (Array.isArray(parsedCards)) setCards(parsedCards.filter((c: any) => c && typeof c.name === "string").map((c: any) => ({name:c.name,quantity:Number(c.quantity) > 0 ? Number(c.quantity) : 1,printing:c.printing && typeof c.printing === "object" ? c.printing : undefined})));
    } catch { localStorage.removeItem(COLLECTION_KEY); }
    try {
      const rawDecks = localStorage.getItem(DECKS_KEY);
      const parsedDecks = rawDecks ? JSON.parse(rawDecks) : [];
      if (Array.isArray(parsedDecks)) setDecks(parsedDecks.filter((d: any) => d && typeof d.id === "string" && typeof d.name === "string").map((d: any) => ({id:d.id,name:d.name,cardNames:Array.isArray(d.cardNames) ? d.cardNames.filter((n: any) => typeof n === "string") : [],cards:Array.isArray(d.cards) ? d.cards.filter((c: any) => c && typeof c.name === "string").map((c: any) => ({name:c.name,quantity:Number(c.quantity) > 0 ? Number(c.quantity) : 1,printing:c.printing && typeof c.printing === "object" ? c.printing : undefined})) : undefined,sourceUrl:typeof d.sourceUrl === "string" ? d.sourceUrl : undefined})));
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
            setMessage("Loaded card details for " + deck.name + ". Cards without a listed Scryfall price will remain marked unavailable.");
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
  const availableCards = useMemo(() => {
    const term = search.trim().toLowerCase();
    return cards.filter((card) => !activeDeck?.cardNames.includes(card.name) && (!term || card.name.toLowerCase().includes(term))).slice(0, 30);
  }, [cards, activeDeck, search]);
  const deckValue = deckCards.reduce((sum, card) => sum + Number(card.printing?.prices?.usd || card.printing?.prices?.usd_foil || 0) * card.quantity, 0);
  const unpricedCards = deckCards.filter((card) => !card.printing?.prices?.usd && !card.printing?.prices?.usd_foil).length;
  const missingCardData = deckCards.filter((card) => !card.printing).length;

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
      const deck = {id:"deck-"+Date.now().toString(36),name:result.name || "Imported Moxfield deck",cardNames:importedCards.map((card) => card.name),cards:importedCards,sourceUrl:moxfieldUrl.trim()};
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
    const deck: Deck = {id:"deck-" + Date.now().toString(36), name:trimmed, cardNames:[]};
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
          <div className="deck-sidebar-title"><h2>Decks & lists</h2><span>{decks.length}</span></div>
          {decks.length === 0 ? <p className="small">You haven't created any decks yet.</p> : decks.map((deck) => <button type="button" key={deck.id} className={activeId === deck.id ? "deck-list-item active" : "deck-list-item"} onClick={() => {setActiveId(deck.id);setMessage("");}}><span>{deck.name}</span><small>{deck.cardNames.length} cards</small></button>)}
        </aside>

        <section className="deck-workspace">
          {!activeDeck ? <div className="deck-empty"><div className="empty-icon">V</div><h2>Create your first deck</h2><p className="sub">Use the form above to make a deck. Once created, you can add cards from your imported collection.</p><a className="scryfall-link" href="/collection">Go to my collection →</a></div> : <>
            <div className="deck-workspace-head"><div><div className="eyebrow">Selected deck</div><h2>{activeDeck.name}</h2><p className="small">{deckCards.length} unique cards · Estimated value ${deckValue.toFixed(2)} · {unpricedCards} without price data · {missingCardData} without card metadata</p>{activeDeck.sourceUrl && <p className="small">Imported from <a className="scryfall-link" href={activeDeck.sourceUrl} target="_blank" rel="noreferrer">Moxfield ↗</a></p>}<p className="small">{pricesLoading ? "Refreshing Scryfall prices…" : priceRefreshAt ? "Price data checked " + priceRefreshAt : "Prices are Scryfall USD reference prices; some printings have no listed price."}</p></div><div className="deck-head-actions"><button type="button" className="text-button" disabled={pricesLoading} onClick={() => {setPriceLookupAttempted([]);setDecks((current) => current.map((deck) => ({...deck,cards:deck.cards?.map((card) => ({...card,printing:undefined}))})));setCards((current) => current.map((card) => ({...card,printing:undefined})));setPriceRefreshAt("");}}>Refresh prices</button><button type="button" className="text-button" onClick={deleteDeck}>Delete deck</button></div></div>
            <div className="deck-add-panel"><label className="control-field"><span>Add cards from your collection</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search your collection…" /></label>
              {cards.length === 0 ? <p className="small">Import your cards first on the <a className="scryfall-link" href="/collection">My collection</a> page.</p> : availableCards.length ? <div className="deck-add-results">{availableCards.map((card) => <div className="deck-add-row" key={card.name}><img src={imageOf(card)} alt="" loading="lazy"/><span><b>{card.name}</b><small>Owned: {card.quantity} · {card.printing?.set_name || "Set unavailable"}</small></span><button type="button" className="text-button" onClick={() => addCard(card.name)}>Add</button></div>)}</div> : <p className="small">{search ? "No matching cards available to add." : "All collection cards are already in this deck."}</p>}
            </div>
            <div className="deck-card-grid">{deckCards.map((card) => <article className="deck-card" key={card.name}><img src={imageOf(card)} alt={card.name} loading="lazy"/><b>{card.name}</b><small>×{card.quantity} · {card.printing?.set_name || "Set unavailable"}</small><button type="button" className="text-button" onClick={() => removeCard(card.name)}>Remove from deck</button></article>)}{deckCards.length === 0 && <p className="small">This deck is empty. Search your collection above and add cards to get started.</p>}</div>
          </>}
        </section>
      </div>
      <footer className="notice">Decks imported from Moxfield are read-only snapshots; update by importing again. Decks and lists are saved in this browser alongside your collection. Cards removed from a deck remain in your collection.</footer>
    </main>
  );
}
