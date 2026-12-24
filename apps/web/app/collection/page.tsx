"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import SiteNav from "../site-nav";

type Printing = {
  id: string; name: string; set: string; set_name: string; collector_number: string;
  rarity: string; type_line: string; colors: string[]; color_identity: string[];
  prices: { usd: string | null; usd_foil: string | null; usd_etched: string | null };
  purchase_uris?: { tcgplayer?: string };
  finishes?: string[]; released_at?: string; image_uris?: { normal?: string; small?: string; large?: string };
  card_faces?: { image_uris?: { normal?: string; small?: string } }[];
};
type Card = { name: string; quantity: number; printing?: Printing; metadataLoaded?: boolean };
type PricePoint = { date: string; usd: number | null; foil: number | null; etched: number | null };
type SortBy = "name-asc" | "name-desc" | "quantity-desc" | "quantity-asc" | "price-desc" | "price-asc" | "set-asc" | "set-desc";
const STORAGE_KEY = "vectra-collection";
const PRICE_HISTORY_KEY = "vectra-price-history";
const PRICE_REFRESH_DAY_KEY = "vectra-market-price-refresh-day";
const colors = [{key:"W",label:"White"},{key:"U",label:"Blue"},{key:"B",label:"Black"},{key:"R",label:"Red"},{key:"G",label:"Green"},{key:"C",label:"Colorless"}];
const marketPriceOf = (card: Card) => card.printing?.prices?.usd ?? card.printing?.prices?.usd_foil ?? card.printing?.prices?.usd_etched ?? null;
const priceOf = (card: Card) => Number(marketPriceOf(card) ?? 0);
const imageOf = (printing?: Printing, name = "") => printing?.image_uris?.normal || printing?.card_faces?.[0]?.image_uris?.normal || "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(name) + "&format=image&version=normal";

export default function CollectionPage() {
  const [cards, setCards] = useState<Card[]>([]);
  const [url, setUrl] = useState("");
  const [showImport, setShowImport] = useState(false);
  const [query, setQuery] = useState("");
  const [sortBy, setSortBy] = useState<SortBy>("name-asc");
  const [colorFilter, setColorFilter] = useState("all");
  const [typeFilter, setTypeFilter] = useState("all");
  const [setFilter, setSetFilter] = useState("all");
  const [rarityFilter, setRarityFilter] = useState("all");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(false);
  const [selected, setSelected] = useState<Card | null>(null);
  const [printings, setPrintings] = useState<Printing[]>([]);
  const [pendingPrinting, setPendingPrinting] = useState<Printing | null>(null);
  const [printingLoading, setPrintingLoading] = useState(false);
  const [ready, setReady] = useState(false);
  const [priceHistory, setPriceHistory] = useState<Record<string, PricePoint[]>>({});
  const lastTrackedSignature = useRef("");
  const lastPriceRefreshDay = useRef("");

  useEffect(() => {
    if (!selected) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const closeOnEscape = (event: KeyboardEvent) => { if (event.key === "Escape") setSelected(null); };
    window.addEventListener("keydown", closeOnEscape);
    return () => { document.body.style.overflow = previousOverflow; window.removeEventListener("keydown", closeOnEscape); };
  }, [selected]);

  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved) as Card[];
        if (Array.isArray(parsed)) setCards(parsed.filter((item: any) => item && typeof item.name === "string" && item.name.length > 0).map((item: any) => {
          const printing = item.printing && typeof item.printing === "object" ? item.printing : undefined;
          // Older imports could be marked loaded after a failed lookup. Treat
          // records without a real Scryfall printing as needing enrichment.
          return { name:item.name, quantity:Number(item.quantity) > 0 ? Number(item.quantity) : 1, printing, metadataLoaded:!!printing?.id };
        }));
      }
    } catch { localStorage.removeItem(STORAGE_KEY); }
    try {
      const savedHistory = localStorage.getItem(PRICE_HISTORY_KEY);
      const parsedHistory = savedHistory ? JSON.parse(savedHistory) : {};
      if (parsedHistory && typeof parsedHistory === "object" && !Array.isArray(parsedHistory)) setPriceHistory(parsedHistory as Record<string, PricePoint[]>);
    } catch { localStorage.removeItem(PRICE_HISTORY_KEY); }
    setReady(true);
  }, []);

  useEffect(() => {
    if (ready) {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(cards));
      localStorage.setItem(PRICE_HISTORY_KEY, JSON.stringify(priceHistory));
    }
  }, [cards, priceHistory, ready]);

  useEffect(() => {
    if (!ready || loading || !cards.length || cards.some((card) => !card.metadataLoaded)) return;
    const today = new Date().toISOString().slice(0, 10);
    if (localStorage.getItem(PRICE_REFRESH_DAY_KEY) === today || lastPriceRefreshDay.current === today) return;
    lastPriceRefreshDay.current = today;
    let cancelled = false;
    let completed = false;

    // Refresh quotes quietly once per day. The collection value stays current
    // without requiring a manual refresh button or exposing sync internals.
    (async () => {
      try {
        const refreshedRows: Printing[] = [];
        for (let offset = 0; offset < cards.length; offset += 75) {
          const batch = cards.slice(offset, offset + 75);
          const ids = batch.map((card) => card.printing?.id).filter((id): id is string => !!id);
          const names = batch.map((card) => card.name);
          const response = await fetch("/api/scryfall/collection", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ids, names }),
            cache: "no-store",
          });
          const result = await response.json();
          if (!response.ok) throw new Error(result.error || "Market quote refresh failed.");
          if (cancelled) return;
          if (Array.isArray(result.cards)) refreshedRows.push(...result.cards as Printing[]);
        }
        if (!cancelled) {
          const byId = new Map(refreshedRows.filter((printing) => printing?.id).map((printing) => [printing.id, printing]));
          const byName = new Map(refreshedRows.filter((printing) => printing?.name).map((printing) => [printing.name, printing]));
          localStorage.setItem(PRICE_REFRESH_DAY_KEY, today);
          completed = true;
          setCards((current) => current.map((card) => {
            const updated = card.printing?.id ? byId.get(card.printing.id) : undefined;
            return { ...card, printing: updated || byName.get(card.name) || card.printing, metadataLoaded: true };
          }));
        }
      } catch {
        // No blocking UI: a later visit retries because the daily marker is not written.
        lastPriceRefreshDay.current = "";
      }
    })();

    return () => {
      cancelled = true;
      if (!completed) lastPriceRefreshDay.current = "";
    };
  }, [cards, ready, loading]);

  useEffect(() => {
    if (!ready || loading) return;
    const missing = cards.filter((card) => !card.metadataLoaded).map((card) => card.name);
    if (!missing.length) return;
    let cancelled = false;
    (async () => {
      try {
        const byName = new Map<string, Printing>();
        for (let offset = 0; offset < missing.length; offset += 75) {
          const batch = missing.slice(offset, offset + 75);
          const response = await fetch("/api/scryfall/collection", { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({names:batch}), cache:"no-store" });
          const result = await response.json();
          if (!response.ok) throw new Error(result.error || "Card details unavailable.");
          const matched = (Array.isArray(result.cards) ? result.cards : []) as Printing[];
          for (const printing of matched) {
            if (printing?.name) byName.set(printing.name, printing);
          }
          if (cancelled) return;
          // Persist each completed batch immediately. If the browser suspends or
          // the user leaves the page, reopening Vectra Optima resumes only unfinished rows.
          try {
            const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]") as Card[];
            const batchNames = new Set(batch);
            const byNameInBatch = new Map(matched.filter((p) => p?.name).map((p) => [p.name, p]));
            localStorage.setItem(STORAGE_KEY, JSON.stringify(saved.map((card) => batchNames.has(card.name)
              ? { ...card, printing: byNameInBatch.get(card.name), metadataLoaded: true }
              : card)));
          } catch { /* Keep in-memory progress even if browser storage is unavailable. */ }
          // Track each completed batch immediately. If the browser suspends the
          // import, the cards already matched still enter persistent market research.
          const trackable = matched.filter((printing) => printing?.id).map((printing) => ({
            id: printing.id!, name: printing.name, set_code: printing.set, collector_number: printing.collector_number,
          }));
          if (trackable.length) {
            try {
              await fetch("/api/market/track", {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ printings: trackable }),
              });
            } catch { /* The final sync effect retries after hydration/enrichment. */ }
          }
          setStatus("Matching saved cards to printings… " + Math.min(offset + batch.length, missing.length) + " / " + missing.length);
        }
        if (cancelled) return;
        setCards((current) => current.map((card) => card.metadataLoaded ? card : ({...card, printing:byName.get(card.name), metadataLoaded:true})));
      } catch (error) {
        if (!cancelled) setStatus(error instanceof Error ? error.message : "Could not load card details.");
      }
    })();
    return () => { cancelled = true; };
  }, [ready, cards, loading]);

  useEffect(() => {
    if (!ready || !cards.length || cards.some((card) => !card.metadataLoaded)) return;
    const date = new Date().toISOString().slice(0, 10);
    setPriceHistory((current) => {
      const next = { ...current };
      let changed = false;
      for (const card of cards) {
        const printing = card.printing;
        if (!printing?.id) continue;
        const usd = printing.prices?.usd == null ? null : Number(printing.prices.usd);
        const foil = printing.prices?.usd_foil == null ? null : Number(printing.prices.usd_foil);
        const etched = printing.prices?.usd_etched == null ? null : Number(printing.prices.usd_etched);
        if (usd == null && foil == null && etched == null) continue;
        const points = next[printing.id] || [];
        const existing = points.findIndex((point) => point.date === date);
        const point = { date, usd, foil, etched };
        if (existing >= 0) {
          if (JSON.stringify(points[existing]) === JSON.stringify(point)) continue;
          next[printing.id] = points.map((item, index) => index === existing ? point : item);
        } else {
          next[printing.id] = [...points, point].slice(-365);
        }
        changed = true;
      }
      return changed ? next : current;
    });
  }, [cards, ready]);
  useEffect(() => {
    if (!ready || !cards.length || cards.some((card) => !card.metadataLoaded)) return;
    const printings = cards.filter((card) => card.printing?.id).map((card) => ({
      id: card.printing!.id, name: card.name, set_code: card.printing!.set, collector_number: card.printing!.collector_number,
    }));
    const signature = printings.map((item) => item.id).sort().join(",");
    if (!signature || signature === lastTrackedSignature.current) return;
    lastTrackedSignature.current = signature;
    (async () => {
      try {
        for (let offset = 0; offset < printings.length; offset += 500) {
          const response = await fetch("/api/market/track", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ printings: printings.slice(offset, offset + 500) }),
          });
          const result = await response.json().catch(() => ({}));
          if (!response.ok) throw new Error(result.error || "Persistent price tracking unavailable.");
        }
      } catch (error) {
        lastTrackedSignature.current = "";
        setStatus("Collection is saved in this browser, but background price tracking could not be updated: " + (error instanceof Error ? error.message : "Unknown tracking error."));
      }
    })();
  }, [cards, ready]);
  useEffect(() => {
    if (!selected) { setPrintings([]); return; }
    let cancelled = false;
    setPrintingLoading(true);
    fetch("/api/scryfall/printings?name=" + encodeURIComponent(selected.name))
      .then(async (response) => {
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Could not load printings.");
        return Array.isArray(result.printings) ? result.printings as Printing[] : [];
      })
      .then((data) => { if (!cancelled) setPrintings(data); })
      .catch((error) => { if (!cancelled) setStatus(error instanceof Error ? error.message : "Printing lookup failed."); })
      .finally(() => { if (!cancelled) setPrintingLoading(false); });
    return () => { cancelled = true; };
  }, [selected?.name]);

  useEffect(() => {
    const id = selected?.printing?.id;
    if (!id) return;
    let cancelled = false;
    fetch("/api/market/prices?printingId=" + encodeURIComponent(id) + "&days=365", { cache: "no-store" })
      .then(async (response) => {
        if (!response.ok) return null;
        return await response.json();
      })
      .then((result) => {
        if (cancelled || !result || !Array.isArray(result.points)) return;
        const points: PricePoint[] = result.points.map((point: any) => ({ date: point.date, usd: point.market, foil: point.foil, etched: point.etched }));
        setPriceHistory((current) => ({ ...current, [id]: points }));
      }).catch(() => {});
    return () => { cancelled = true; };
  }, [selected?.printing?.id]);


  const sets = useMemo(() => [...new Set(cards.map((card) => card.printing?.set_name).filter(Boolean) as string[])].sort(), [cards]);
  const filtered = useMemo(() => {
    const search = query.trim().toLowerCase();
    return cards.filter((card) => {
      const p = card.printing;
      const colorMatch = colorFilter === "all" || (colorFilter === "C" ? !p?.colors?.length : p?.color_identity?.includes(colorFilter));
      const typeMatch = typeFilter === "all" || (p?.type_line || "").toLowerCase().includes(typeFilter);
      const setMatch = setFilter === "all" || p?.set_name === setFilter;
      const rarityMatch = rarityFilter === "all" || p?.rarity === rarityFilter;
      return card.name.toLowerCase().includes(search) && colorMatch && typeMatch && setMatch && rarityMatch;
    }).sort((a,b) => {
      if (sortBy === "quantity-desc") return b.quantity-a.quantity || a.name.localeCompare(b.name);
      if (sortBy === "quantity-asc") return a.quantity-b.quantity || a.name.localeCompare(b.name);
      if (sortBy === "price-desc") return priceOf(b)-priceOf(a) || a.name.localeCompare(b.name);
      if (sortBy === "price-asc") return priceOf(a)-priceOf(b) || a.name.localeCompare(b.name);
      if (sortBy === "set-asc" || sortBy === "set-desc") return (sortBy === "set-asc" ? 1 : -1) * (a.printing?.set_name || "").localeCompare(b.printing?.set_name || "");
      return sortBy === "name-desc" ? b.name.localeCompare(a.name) : a.name.localeCompare(b.name);
    });
  }, [cards, query, sortBy, colorFilter, typeFilter, setFilter, rarityFilter]);

  const totalCards = cards.reduce((sum, card) => sum + card.quantity, 0);
  const collectionValue = cards.reduce((sum, card) => sum + priceOf(card) * card.quantity, 0);
  const pricedNames = cards.filter((card) => marketPriceOf(card) != null).length;
  const unpricedNames = cards.length - pricedNames;
  const displayedValue = filtered.reduce((sum, card) => sum + priceOf(card) * card.quantity, 0);

  async function enrich(names: string[]) {
    const byName = new Map<string, Printing>();
    for (let offset = 0; offset < names.length; offset += 75) {
      const batch = names.slice(offset, offset + 75);
      const response = await fetch("/api/scryfall/collection", { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({names:batch}), cache:"no-store" });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not load Scryfall details.");
      for (const printing of (Array.isArray(result.cards) ? result.cards : []) as Printing[]) {
        if (printing?.name) byName.set(printing.name, printing);
      }
      setStatus("Matching card data and prices… " + Math.min(offset + batch.length, names.length) + " / " + names.length);
    }
    const cards = names.map((name) => byName.get(name));
    const priced = cards.filter((card) => card?.prices?.usd != null || card?.prices?.usd_foil != null || card?.prices?.usd_etched != null).length;
    return { cards, priced, unmatched: cards.filter((card) => !card).length, unpriced: cards.filter((card) => !!card && card.prices?.usd == null && card.prices?.usd_foil == null && card.prices?.usd_etched == null).length };
  }

  async function importCollection(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); setLoading(true); setStatus("Importing collection and matching card data…");
    try {
      const response = await fetch("/api/moxfield/collection", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url})});
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Collection import failed.");
      const imported = result.cards as {name:string;quantity:number}[];
      // A collection refresh must not silently strand cards already assigned to decks.
      const savedDecks = JSON.parse(localStorage.getItem("vectra-decks") || "[]");
      const allocated = new Map<string, number>();
      if (Array.isArray(savedDecks)) {
        for (const deck of savedDecks) {
          if (!deck || typeof deck !== "object") continue;
          const entries = deck.allocations && typeof deck.allocations === "object"
            ? Object.entries(deck.allocations)
            : Array.isArray(deck.cardNames) ? deck.cardNames.map((name: string) => [name, 1] as [string, number]) : [];
          for (const [name, quantity] of entries) allocated.set(name, (allocated.get(name) || 0) + Math.max(0, Number(quantity) || 0));
        }
      }
      const importedQuantities = new Map(imported.map((card) => [card.name, Math.max(0, Number(card.quantity) || 0)]));
      const conflicts = [...allocated.entries()].filter(([name, quantity]) => quantity > (importedQuantities.get(name) || 0));
      if (conflicts.length) {
        const details = conflicts.slice(0, 4).map(([name, quantity]) => name + " (" + quantity + " assigned)").join(", ");
        throw new Error("This import has fewer copies than your decks currently use: " + details + ". Remove those cards from your decks first, then import again. Your current collection was not changed.");
      }
      setCards(imported.map((card) => ({...card})));
      try {
        const metadata = await enrich(imported.map((card) => card.name));
        setCards(imported.map((card,index) => ({...card,printing:metadata.cards[index],metadataLoaded:true})));
        setShowImport(false);
        setStatus("Imported " + result.totalCards + " cards across " + result.totalUnique + " unique names" + (result.sourceName ? " from “" + result.sourceName + "”" : "") + ". TCGplayer quotes found for " + metadata.priced + " of " + imported.length + " unique names; " + metadata.unpriced + " matched without a quote and " + metadata.unmatched + " unmatched.");
      } catch (metadataError) {
        // Keep failed lookups retryable. Marking these rows as loaded would
        // permanently skip metadata enrichment and therefore market tracking.
        setCards(imported.map((card) => ({ ...card, metadataLoaded: false })));
        setStatus("Imported " + result.totalCards + " cards across " + result.totalUnique + " unique names, but card matching is still pending: " + (metadataError instanceof Error ? metadataError.message : "Scryfall lookup unavailable.") + " Vectra Optima will retry in smaller batches automatically.");
      }
    } catch (error) { setStatus(error instanceof Error ? error.message : "Collection import failed."); }
    finally { setLoading(false); }
  }

  function choosePrinting(printing: Printing) {
    setPendingPrinting(printing);
  }
  function saveSelectedPrinting() {
    if (!selected || !pendingPrinting) return;
    setCards((current) => current.map((card) => card.name === selected.name ? {...card,printing:pendingPrinting,metadataLoaded:true} : card));
    setSelected((current) => current ? {...current,printing:pendingPrinting} : current);
    setPendingPrinting(null);
    setStatus("Saved " + selected.name + " as " + (pendingPrinting.set_name || "the selected printing") + ".");
  }
  function clearCollection() {
    const savedDecks = JSON.parse(localStorage.getItem("vectra-decks") || "[]");
    const hasAllocations = Array.isArray(savedDecks) && savedDecks.some((deck: any) =>
      deck?.allocations && Object.values(deck.allocations).some((quantity: any) => Number(quantity) > 0) ||
      Array.isArray(deck?.cardNames) && deck.cardNames.length > 0 ||
      Array.isArray(deck?.cards) && deck.cards.length > 0
    );
    if (hasAllocations) {
      setStatus("Your collection contains cards assigned to decks. Remove those deck allocations before clearing the collection.");
      return;
    }
    if (!window.confirm("Clear the collection saved in this browser?")) return;
    setCards([]); setStatus("Collection cleared.");
  }

  return (
    <main className="shell">
      <SiteNav status="Collection" />
      <section className="hero"><div className="eyebrow">Your cards / MTG</div><h1>My collection</h1><p className="sub">Filter by color, type, set, and rarity. Select a card to choose the exact printing and compare TCGplayer Market Prices across versions.</p></section>
      {cards.length === 0 || showImport ? (
      <section className="panel">
        <h2>Import from Moxfield</h2>
        <p className="helper-text">Paste a public Moxfield collection link or decklist link. The importer reads collection inventory or a deck’s mainboard and commander cards.</p>
        <form className="import-form" onSubmit={importCollection}>
          <input aria-label="Moxfield collection URL" type="url" placeholder="https://www.moxfield.com/collection/… or /decks/…" value={url} onChange={(event) => setUrl(event.target.value)} required />
          <button className="primary-button" type="submit" disabled={loading}>{loading ? "Importing…" : "Import cards"}</button>
        </form>
        {status && <p className="import-status" role="status">{status}</p>}
        <p className="helper-text">Read-only import. Collection is stored in this browser only. Market values use TCGplayer-reported USD data supplied through Scryfall. Daily history is currently saved in this browser; values are estimates, not guaranteed sale prices.</p>
      </section>
      ) : (
        <div className="collection-import-compact">
          <span>{status || "Your Moxfield collection is loaded."}</span>
          <button className="text-button" type="button" onClick={() => setShowImport(true)}>Update collection</button>
        </div>
      )}

      <section className="collection-value-overview" aria-label="Collection market value breakdown">
        <div className="collection-value-total"><span>Estimated total market value</span><strong>${collectionValue.toFixed(2)}</strong></div>
        <div className="collection-value-metric"><strong>{totalCards.toLocaleString()}</strong><span>Cards owned</span></div>
        <div className="collection-value-metric"><strong>{cards.length.toLocaleString()}</strong><span>Unique names</span></div>
        <div className="collection-value-metric"><strong>{pricedNames.toLocaleString()} / {cards.length.toLocaleString()}</strong><span>Names with market quotes · {unpricedNames.toLocaleString()} without</span></div>
        <div className="collection-value-actions">{cards.length>0 && <button className="text-button" type="button" onClick={clearCollection}>Clear collection</button>}</div>
      </section>
      {cards.length>0 ? <>
        <section className="collection-controls collection-controls-rich" aria-label="Collection filters and sorting">
          <input className="search-input collection-search" aria-label="Search collection" placeholder="Search card name…" value={query} onChange={(event)=>setQuery(event.target.value)} />
          <label className="control-field"><span>Sort by</span><select value={sortBy} onChange={(event)=>setSortBy(event.target.value as SortBy)}>
            <option value="name-asc">Name (A–Z)</option><option value="name-desc">Name (Z–A)</option><option value="price-desc">Price (high to low)</option><option value="price-asc">Price (low to high)</option><option value="set-asc">Set (A–Z)</option><option value="set-desc">Set (Z–A)</option><option value="quantity-desc">Quantity (high to low)</option><option value="quantity-asc">Quantity (low to high)</option>
          </select></label>
          <label className="control-field"><span>Color identity</span><select value={colorFilter} onChange={(event)=>setColorFilter(event.target.value)}><option value="all">All colors</option>{colors.map((c)=><option key={c.key} value={c.key}>{c.label}</option>)}</select></label>
          <label className="control-field"><span>Card type</span><select value={typeFilter} onChange={(event)=>setTypeFilter(event.target.value)}><option value="all">All types</option><option value="creature">Creature</option><option value="instant">Instant</option><option value="sorcery">Sorcery</option><option value="artifact">Artifact</option><option value="enchantment">Enchantment</option><option value="planeswalker">Planeswalker</option><option value="land">Land</option><option value="battle">Battle</option></select></label>
          <label className="control-field"><span>Set</span><select value={setFilter} onChange={(event)=>setSetFilter(event.target.value)}><option value="all">All sets</option>{sets.map((set)=><option key={set} value={set}>{set}</option>)}</select></label>
          <label className="control-field"><span>Rarity</span><select value={rarityFilter} onChange={(event)=>setRarityFilter(event.target.value)}><option value="all">All rarities</option><option value="common">Common</option><option value="uncommon">Uncommon</option><option value="rare">Rare</option><option value="mythic">Mythic</option></select></label>
        </section>
        <div className="results-line"><span>Showing {filtered.length.toLocaleString()} of {cards.length.toLocaleString()} unique names</span><span>{filtered.reduce((n,c)=>n+c.quantity,0).toLocaleString()} copies · Filtered TCGplayer Market Price: ${displayedValue.toFixed(2)}</span></div>
        <section className="collection-grid" aria-label="Collection cards">
          {filtered.map((card)=><button className="inventory-card" type="button" key={card.name} onClick={()=>{setSelected(card);setPendingPrinting(card.printing || null);}}>
            <img className="card-art" src={imageOf(card.printing,card.name)} alt={card.name} loading="lazy" />
            <b>×{card.quantity}</b><span>{card.name}</span><small className="inventory-meta">{card.printing?.set_name || "Loading set…"} · {card.printing?.rarity || "—"}</small><strong className="inventory-price">{marketPriceOf(card) ? "$"+marketPriceOf(card) : "No TCGplayer quote"}</strong>
          </button>)}
          {filtered.length===0 && <p className="small">No cards match these filters.</p>}
        </section>
      </> : <section className="panel empty-collection"><div className="empty-icon">V</div><h2>Your collection will live here</h2><p className="sub">Import a public Moxfield collection or decklist to see card images, printings, prices, and advanced filters.</p></section>}
      {selected && <div className="modal-backdrop" onClick={()=>setSelected(null)}><div className="printing-modal" onClick={(event)=>event.stopPropagation()}>
        <button className="modal-close" type="button" onClick={()=>setSelected(null)}>×</button>
        <div className="printing-feature"><img className="printing-art" src={imageOf(selected.printing,selected.name)} alt={selected.name}/><div><div className="eyebrow">Your selected printing</div><h2>{selected.name}</h2><p className="sub">Owned: {selected.quantity} · {selected.printing?.set_name || "Set unavailable"} · #{selected.printing?.collector_number || "—"}</p><div className="price-list"><span>TCGplayer Market Price: <b>{marketPriceOf(selected) ? "$"+marketPriceOf(selected) : "—"}</b></span><span>Foil Market: <b>{selected.printing?.prices?.usd_foil ? "$"+selected.printing.prices.usd_foil : "—"}</b></span><span>Etched Market: <b>{selected.printing?.prices?.usd_etched ? "$"+selected.printing.prices.usd_etched : "—"}</b></span></div><p className="helper-text">Select the version that matches the physical card you own. TCGplayer-reported market prices are estimates and may be missing for some printings.</p>
<section className="price-history-panel">
  <div className="printing-list-head"><h3>Price history</h3><span>{selected.printing?.id ? (priceHistory[selected.printing.id]?.length || 0) + " daily points" : "No printing selected"}</span></div>
  {(() => {
    const points = selected.printing?.id ? (priceHistory[selected.printing.id] || []).slice(-30) : [];
    const values = points.map((point) => point.usd ?? point.foil ?? point.etched).filter((value): value is number => value != null && Number.isFinite(value));
    const min = values.length ? Math.min(...values) : 0;
    const max = values.length ? Math.max(...values) : 0;
    const first = values[0];
    const last = values[values.length - 1];
    const change = first && first !== 0 && last != null ? ((last - first) / first) * 100 : null;
    return points.length ? <>
      <div className="price-history-bars">{points.map((point) => {
        const value = point.usd ?? point.foil ?? point.etched;
        const height = value == null ? 0 : max === min ? 65 : 12 + ((value - min) / (max - min)) * 88;
        return <div className="price-history-bar-wrap" key={point.date} title={point.date + ": " + (value == null ? "unavailable" : "$" + value.toFixed(2))}><i style={{height: height + "%"}} /></div>;
      })}</div>
      <div className="price-history-summary"><span>{points[0].date} · ${first?.toFixed(2) || "—"}</span><b className={change == null ? "" : change >= 0 ? "price-up" : "price-down"}>{change == null ? "Not enough data" : (change >= 0 ? "+" : "") + change.toFixed(1) + "% over sampled period"}</b><span>{points[points.length - 1].date} · ${last?.toFixed(2) || "—"}</span></div>
    </> : <p className="helper-text">No history yet. Daily market history will appear as new observations are collected.</p>;
  })()}
</section></div></div>
        <div className="printing-list-head"><h3>Available printings</h3><span>{printingLoading?"Loading versions…":`${printings.length} versions`}</span></div>
        <div className="printing-list">{printings.map((printing)=><button type="button" className={(pendingPrinting?.id || selected.printing?.id)===printing.id?"printing-option active":"printing-option"} key={printing.id} onClick={()=>choosePrinting(printing)}>
          <img src={imageOf(printing,printing.name)} alt="" loading="lazy"/><span><b>{printing.set_name}</b><small>{printing.released_at || "Release date n/a"} · #{printing.collector_number} · {printing.rarity}{printing.finishes?.includes("foil")?" · Foil available":""}</small></span><strong>{printing.prices?.usd || printing.prices?.usd_foil || printing.prices?.usd_etched ? "$"+(printing.prices.usd || printing.prices.usd_foil || printing.prices.usd_etched) : "—"}</strong>
        </button>)}</div>
        <button className="primary-button" type="button" disabled={!pendingPrinting || pendingPrinting.id===selected.printing?.id} onClick={saveSelectedPrinting}>Save selected printing</button><div className="card-viewer-bottom-actions"><button type="button" className="card-viewer-bottom-close" onClick={()=>setSelected(null)}>Close</button></div>
        {selected.printing?.purchase_uris?.tcgplayer && <a className="scryfall-link" href={selected.printing.purchase_uris.tcgplayer} target="_blank" rel="noreferrer">View on TCGplayer ↗</a>} <a className="scryfall-link" href={"https://scryfall.com/search?q="+encodeURIComponent('!"'+selected.name+'"')} target="_blank" rel="noreferrer">View all printings on Scryfall ↗</a>
      </div></div>}
      <footer className="notice">Card metadata and TCGplayer Market Price is supplied through Scryfall, with TCGCSV daily market-price fallback when Scryfall has no quote. Price history is stored in Vectra PostgreSQL when connected; browser-local snapshots remain a fallback. Collection quantities and selected printings are still stored in this browser. Vectra does not execute trades.</footer>
    </main>
  );
}
