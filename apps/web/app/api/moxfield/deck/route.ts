import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const maxDuration = 30;

type CardEntry = { quantity?: number; card?: { name?: string }; name?: string };
type DeckPayload = {
  name?: string;
  publicId?: string;
  mainboard?: Record<string, CardEntry> | CardEntry[];
  commanders?: Record<string, CardEntry> | CardEntry[];
  sideboard?: Record<string, CardEntry> | CardEntry[];
  boards?: Record<string, Record<string, CardEntry> | CardEntry[]>;
};

function deckId(input: string): string | null {
  try {
    const url = new URL(input);
    if (!["moxfield.com", "www.moxfield.com"].includes(url.hostname.toLowerCase())) return null;
    return url.pathname.match(/\/decks\/([\w-]+)/i)?.[1] ?? null;
  } catch { return null; }
}

function collectBoard(board: Record<string, CardEntry> | CardEntry[] | undefined, counts: Map<string, number>) {
  const entries = Array.isArray(board) ? board : board && typeof board === "object" ? Object.values(board) : [];
  for (const entry of entries) {
    const name = entry?.card?.name?.trim() || entry?.name?.trim();
    const quantity = Number(entry?.quantity ?? 1);
    if (name && Number.isFinite(quantity) && quantity > 0) counts.set(name, (counts.get(name) || 0) + quantity);
  }
}

export async function POST(request: NextRequest) {
  try {
    const body = await request.json() as { url?: string };
    const id = body.url ? deckId(body.url.trim()) : null;
    if (!id) return NextResponse.json({ error: "Enter a public Moxfield deck URL, such as https://www.moxfield.com/decks/…" }, { status: 400 });

    const response = await fetch("https://api2.moxfield.com/v2/decks/all/" + encodeURIComponent(id), {
      headers: { Accept: "application/json", "User-Agent": "Vectra-MTG-Deck-Importer/0.1 (read-only)" },
      cache: "no-store"
    });
    if (response.status === 403 || response.status === 429) {
      return NextResponse.json({ error: "Moxfield blocked or rate-limited the request. Check that the deck is public and try again later." }, { status: 502 });
    }
    if (!response.ok) return NextResponse.json({ error: "Moxfield did not return this deck (HTTP " + response.status + "). Check that the link is a public deck share URL." }, { status: 502 });

    const payload = await response.json() as DeckPayload;
    const counts = new Map<string, number>();
    collectBoard(payload.mainboard, counts);
    collectBoard(payload.commanders, counts);
    collectBoard(payload.sideboard, counts);
    if (payload.boards && typeof payload.boards === "object") {
      for (const [key, board] of Object.entries(payload.boards)) {
        if (!["mainboard", "commanders", "sideboard"].includes(key.toLowerCase())) continue;
        collectBoard(board, counts);
      }
    }
    const cards = [...counts.entries()].map(([name, quantity]) => ({ name, quantity })).sort((a, b) => a.name.localeCompare(b.name));
    if (!cards.length) return NextResponse.json({ error: "No cards were found. Confirm the deck is public and contains a mainboard, commander, or sideboard." }, { status: 502 });

    return NextResponse.json({
      name: typeof payload.name === "string" && payload.name.trim() ? payload.name.trim() : "Imported Moxfield deck",
      cards,
      totalCards: cards.reduce((sum, card) => sum + card.quantity, 0),
      totalUnique: cards.length
    });
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Moxfield deck import failed." }, { status: 502 });
  }
}
