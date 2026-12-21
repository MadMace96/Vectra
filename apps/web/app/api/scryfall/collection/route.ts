import { NextRequest, NextResponse } from "next/server";
import { buildScryfallIdentifiers, findUnpricedFallbackNames, MAX_NAMED_FALLBACKS } from "../../../../lib/scryfall.mjs";

export const runtime = "nodejs";
export const maxDuration = 60;

export async function POST(req: NextRequest) {
  try {
    const body = await req.json() as { names?: string[]; ids?: string[] };
    const names = [...new Set((body.names || []).filter((n) => typeof n === "string" && n.trim()).map((n) => n.trim()))];
    const ids = [...new Set((body.ids || []).filter((id) => typeof id === "string" && id.trim()).map((id) => id.trim()))];
    const identifiers = buildScryfallIdentifiers(ids, names);
    if (!identifiers.length) return NextResponse.json({ cards: [] });
    const resolved: any[] = [];
    const notFound: unknown[] = [];
    for (let i = 0; i < identifiers.length; i += 75) {
      const batch = identifiers.slice(i, i + 75);
      const response = await fetch("https://api.scryfall.com/cards/collection", {
        method: "POST",
        headers: { "Content-Type": "application/json", "User-Agent": "Merx-MTG/0.1", "Accept": "application/json;q=0.9,*/*;q=0.8" },
        body: JSON.stringify({ identifiers: batch }),
        cache: "no-store",
      });
      if (!response.ok) throw new Error("Scryfall card metadata lookup failed (HTTP " + response.status + ").");
      const data = await response.json() as { data?: unknown[]; not_found?: unknown[] };
      resolved.push(...(data.data || []));
      notFound.push(...(data.not_found || []));
      if (i + 75 < identifiers.length) await new Promise((resolve) => setTimeout(resolve, 110));
    }
    // Keep the matched Scryfall printing, but retry an unpriced name against
    // the named-card endpoint to obtain a current printing when possible.
    const byName = new Map<string, any>(resolved.filter((card) => card && typeof card.name === "string").map((card) => [card.name.toLowerCase(), card]));
    const fallbackNames = findUnpricedFallbackNames(names, byName);
    // Sequential, bounded named lookups prevent request bursts and serverless timeouts.
    const fallbackBatch = fallbackNames.slice(0, MAX_NAMED_FALLBACKS);
    for (const name of fallbackBatch) {
      await new Promise((resolve) => setTimeout(resolve, 130));
      try {
        const response = await fetch("https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(name), {
          headers: { "User-Agent": "Merx-MTG/0.1", "Accept": "application/json" },
          cache: "no-store",
          signal: AbortSignal.timeout(2500),
        });
        if (response.ok) {
          const card = await response.json();
          if (card?.name) {
            const key = String(card.name).toLowerCase();
            const old = byName.get(key);
            if (!old || (old.prices?.usd == null && old.prices?.usd_foil == null && old.prices?.usd_etched == null)) byName.set(key, card);
          }
        }
      } catch { /* Preserve original printing; report unavailable pricing explicitly. */ }
    }
    const cards = [...byName.values()];
    const priced = cards.filter((card) => card.prices?.usd != null || card.prices?.usd_foil != null || card.prices?.usd_etched != null).length;
    return NextResponse.json({ cards, diagnostics: { requested: identifiers.length, matched: cards.length, priced, unpriced: cards.length - priced, notFound, namedFallbacks: fallbackBatch.length, fallbackSkipped: Math.max(0, fallbackNames.length - fallbackBatch.length), unpricedNames: cards.filter((card) => card.prices?.usd == null && card.prices?.usd_foil == null && card.prices?.usd_etched == null).map((card) => card.name) } });
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Metadata lookup failed." }, { status: 502 });
  }
}
