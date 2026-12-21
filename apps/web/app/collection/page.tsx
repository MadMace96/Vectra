"use client";

import { useEffect, useMemo, useState } from "react";

type Card = { name: string; quantity: number };
type SortBy = "name-asc" | "name-desc" | "quantity-desc" | "quantity-asc";
type QuantityFilter = "all" | "duplicates" | "singletons";
const STORAGE_KEY = "vectra-collection";
const cardImage = (name: string) =>
  "https://api.scryfall.com/cards/named?exact=" +
  encodeURIComponent(name) +
  "&format=image&version=normal";

export default function CollectionPage() {
  const [cards, setCards] = useState<Card[]>([]);
  const [url, setUrl] = useState("");
  const [query, setQuery] = useState("");
  const [sortBy, setSortBy] = useState<SortBy>("name-asc");
  const [quantityFilter, setQuantityFilter] = useState<QuantityFilter>("all");
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(false);
  const [selected, setSelected] = useState<Card | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved) as Card[];
        if (Array.isArray(parsed)) setCards(parsed);
      }
    } catch {
      localStorage.removeItem(STORAGE_KEY);
    }
    setReady(true);
  }, []);

  useEffect(() => {
    if (ready) localStorage.setItem(STORAGE_KEY, JSON.stringify(cards));
  }, [cards, ready]);

  const filtered = useMemo(() => {
    const search = query.trim().toLowerCase();
    return cards
      .filter((card) => card.name.toLowerCase().includes(search))
      .filter((card) => quantityFilter === "all" ||
        (quantityFilter === "duplicates" ? card.quantity > 1 : card.quantity === 1))
      .sort((a, b) => {
        if (sortBy === "quantity-desc") return b.quantity - a.quantity || a.name.localeCompare(b.name);
        if (sortBy === "quantity-asc") return a.quantity - b.quantity || a.name.localeCompare(b.name);
        return sortBy === "name-desc" ? b.name.localeCompare(a.name) : a.name.localeCompare(b.name);
      });
  }, [cards, query, sortBy, quantityFilter]);

  const totalCards = cards.reduce((sum, card) => sum + card.quantity, 0);
  const duplicateCards = cards.filter((card) => card.quantity > 1).length;
  const displayedCopies = filtered.reduce((sum, card) => sum + card.quantity, 0);

  async function importCollection(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setStatus("Connecting to Moxfield…");
    try {
      const response = await fetch("/api/moxfield/collection", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Collection import failed.");
      setCards(result.cards as Card[]);
      setStatus(`Imported ${result.totalUnique} unique cards (${result.totalCards} total).`);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Collection import failed.");
    } finally {
      setLoading(false);
    }
  }

  function clearCollection() {
    if (!window.confirm("Clear the collection saved in this browser?")) return;
    setCards([]);
    setStatus("Collection cleared.");
  }

  return (
    <main className="shell">
      <header className="topbar">
        <a className="brand" href="/">
          <img className="brand-mark" src="/vectra-mark.svg" alt="" />
          <span>VECTRA</span>
        </a>
        <nav className="nav">
          <a href="/">Dashboard</a>
          <a href="/collection" aria-current="page">My collection</a>
          <a href="/#research">Research</a>
        </nav>
        <span className="status">Collection</span>
      </header>

      <section className="hero">
        <div className="eyebrow">Your cards / MTG</div>
        <h1>My collection</h1>
        <p className="sub">Browse your cards, sort your inventory, and narrow it down just like a collection manager.</p>
      </section>

      <section className="panel">
        <h2>Import from Moxfield</h2>
        <p className="helper-text">Paste a public Moxfield collection share link. Moxfield collections are private by default; make yours public before importing.</p>
        <form className="import-form" onSubmit={importCollection}>
          <input aria-label="Moxfield collection URL" type="url" placeholder="https://www.moxfield.com/collection/…" value={url} onChange={(event) => setUrl(event.target.value)} required />
          <button className="primary-button" type="submit" disabled={loading}>{loading ? "Importing…" : "Import collection"}</button>
        </form>
        {status && <p className="import-status" role="status">{status}</p>}
        <p className="helper-text">Read-only import. Your collection is saved in this browser only and does not sync between devices yet. Moxfield’s collection endpoint is unofficial and may change.</p>
      </section>

      <div className="collection-toolbar">
        <div>
          <h2>{cards.length ? `${cards.length.toLocaleString()} unique cards` : "Collection overview"}</h2>
          <p className="small">{totalCards.toLocaleString()} total copies · {duplicateCards.toLocaleString()} entries with duplicates</p>
        </div>
        {cards.length > 0 && <button className="text-button" type="button" onClick={clearCollection}>Clear collection</button>}
      </div>

      {cards.length > 0 ? (
        <>
          <section className="collection-controls" aria-label="Collection filters and sorting">
            <input className="search-input collection-search" aria-label="Search collection" placeholder="Search card name…" value={query} onChange={(event) => setQuery(event.target.value)} />
            <label className="control-field"><span>Sort by</span>
              <select value={sortBy} onChange={(event) => setSortBy(event.target.value as SortBy)}>
                <option value="name-asc">Name (A–Z)</option>
                <option value="name-desc">Name (Z–A)</option>
                <option value="quantity-desc">Quantity (high to low)</option>
                <option value="quantity-asc">Quantity (low to high)</option>
              </select>
            </label>
            <label className="control-field"><span>Quantity</span>
              <select value={quantityFilter} onChange={(event) => setQuantityFilter(event.target.value as QuantityFilter)}>
                <option value="all">All cards</option>
                <option value="duplicates">Duplicates (2+)</option>
                <option value="singletons">Single copies</option>
              </select>
            </label>
          </section>
          <div className="results-line"><span>Showing {filtered.length.toLocaleString()} of {cards.length.toLocaleString()} card names</span><span>{displayedCopies.toLocaleString()} copies in view</span></div>
          <section className="collection-grid" aria-label="Collection cards">
            {filtered.map((card) => (
              <button className="inventory-card" type="button" key={card.name} onClick={() => setSelected(card)}>
                <img className="card-art" src={cardImage(card.name)} alt={card.name} loading="lazy" />
                <b>×{card.quantity}</b><span>{card.name}</span>
              </button>
            ))}
            {filtered.length === 0 && <p className="small">No cards match these filters.</p>}
          </section>
        </>
      ) : (
        <section className="panel empty-collection">
          <div className="empty-icon">V</div><h2>Your collection will live here</h2>
          <p className="sub">Import a public Moxfield collection to see card images, quantities, and a searchable inventory in one place.</p>
        </section>
      )}

      {selected && (
        <div className="modal-backdrop" onClick={() => setSelected(null)}>
          <div className="card-modal" onClick={(event) => event.stopPropagation()}>
            <button className="modal-close" type="button" onClick={() => setSelected(null)}>×</button>
            <img className="card-art" src={cardImage(selected.name)} alt={selected.name} />
            <div><h2>{selected.name}</h2><p className="sub">Quantity owned: {selected.quantity}</p>
              <a className="scryfall-link" href={"https://scryfall.com/search?q=" + encodeURIComponent('!"' + selected.name + '"')} target="_blank" rel="noreferrer">View printings on Scryfall ↗</a>
            </div>
          </div>
        </div>
      )}
      <footer className="notice">Collection data is stored locally in this browser. Vectra does not execute trades.</footer>
    </main>
  );
}
