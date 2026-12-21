import { NextRequest, NextResponse } from "next/server";
import { buildScryfallIdentifiers, findUnpricedFallbackNames } from "../../../../lib/scryfall.mjs";

export const runtime = "nodejs";
export const maxDuration = 60;

const hasMarketPrice = (card: any) =>
  card?.prices?.usd != null || card?.prices?.usd_foil != null || card?.prices?.usd_etched != null;

async function fetchCollectionBatch(identifiers: Array<{ id: string } | { name: string }>) {
  const response = await fetch("https://api.scryfall.com/cards/collection", {
    method: "POST",
    headers: { "Content-Type": "application/json", "User-Agent": "Merx-MTG/0.2", "Accept": "application/json;q=0.9,*/*;q=0.8" },
    body: JSON.stringify({ identifiers }),
    cache: "no-store",
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) throw new Error("Scryfall card metadata lookup failed (HTTP " + response.status + ").");
  return await response.json() as { data?: any[]; not_found?: unknown[] };
}

export async function POST(req: NextRequest) {
  try {
    const body = await req.json() as { names?: string[]; ids?: string[] };
    const names = [...new Set((body.names || []).filter((n) => typeof n === "string" && n.trim()).map((n) => n.trim()))];
    const ids = [...new Set((body.ids || []).filter((id) => typeof id === "string" && id.trim()).map((id) => id.trim()))];
    const identifiers = buildScryfallIdentifiers(ids, names);
    if (!identifiers.length) return NextResponse.json({ cards: [], diagnostics: { requested: 0, matched: 0, priced: 0, unpriced: 0, fallbackRequested: 0, fallbackMatched: 0, fallbackSkipped: 0, notFound: [] } });

    const byName = new Map<string, any>();
    const notFound: unknown[] = [];
    for (let i = 0; i < identifiers.length; i += 75) {
      const data = await fetchCollectionBatch(identifiers.slice(i, i + 75));
      for (const card of data.data || []) {
        if (card?.name) byName.set(String(card.name).toLowerCase(), card);
      }
      notFound.push(...(data.not_found || []));
      if (i + 75 < identifiers.length) await new Promise((resolve) => setTimeout(resolve, 110));
    }

    // Retry every unpriced name in batches. This uses Scryfall's collection
    // endpoint rather than one /named request per card, avoiding long serial
    // waits and the old 15-card fallback ceiling.
    const fallbackNames = ids.length ? findUnpricedFallbackNames(names, byName) : [];
    let fallbackMatched = 0;
    const fallbackIdentifiers = buildScryfallIdentifiers([], fallbackNames);
    for (let i = 0; i < fallbackIdentifiers.length; i += 75) {
      if (i > 0 || identifiers.length > 0) await new Promise((resolve) => setTimeout(resolve, 110));
      const data = await fetchCollectionBatch(fallbackIdentifiers.slice(i, i + 75));
      for (const card of data.data || []) {
        if (!card?.name) continue;
        fallbackMatched += 1;
        const key = String(card.name).toLowerCase();
        const old = byName.get(key);
        if (!old || (!hasMarketPrice(old) && hasMarketPrice(card))) byName.set(key, card);
      }
      notFound.push(...(data.not_found || []));
    }

    const cards = [...byName.values()];
    const priced = cards.filter(hasMarketPrice).length;
    const unpricedNames = cards.filter((card) => !hasMarketPrice(card)).map((card) => card.name);
    return NextResponse.json({
      cards,
      diagnostics: {
        requested: identifiers.length,
        matched: cards.length,
        priced,
        unpriced: cards.length - priced,
        notFound,
        fallbackRequested: fallbackNames.length,
        fallbackMatched,
        fallbackSkipped: 0,
        unpricedNames,
      },
    });
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Metadata lookup failed." }, { status: 502 });
  }
}
