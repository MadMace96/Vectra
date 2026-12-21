import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const maxDuration = 60;

export async function POST(req: NextRequest) {
  try {
    const body = await req.json() as { names?: string[]; ids?: string[] };
    const names = [...new Set((body.names || []).filter((n) => typeof n === "string" && n.trim()).map((n) => n.trim()))];
    const ids = [...new Set((body.ids || []).filter((id) => typeof id === "string" && id.trim()).map((id) => id.trim()))];
    const identifiers = [...ids.map((id) => ({ id })), ...names.map((name) => ({ name }))];
    if (!identifiers.length) return NextResponse.json({ cards: [] });
    const resolved: any[] = [];
    const notFound: unknown[] = [];
    for (let i = 0; i < identifiers.length; i += 75) {
      const batch = identifiers.slice(i, i + 75);
      const response = await fetch("https://api.scryfall.com/cards/collection", {
        method: "POST",
        headers: { "Content-Type": "application/json", "User-Agent": "Vectra-MTG/0.2", "Accept": "application/json;q=0.9,*/*;q=0.8" },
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
    const basicLands = new Set(["plains", "island", "swamp", "mountain", "forest", "wastes", "snow-covered plains", "snow-covered island", "snow-covered swamp", "snow-covered mountain", "snow-covered forest"]);
    const fallbackNames = names.filter((name) => {
      const prices = byName.get(name.toLowerCase())?.prices || {};
      return !basicLands.has(name.toLowerCase()) && prices.usd == null && prices.usd_foil == null && prices.usd_etched == null;
    });
    // Stagger named lookups at <8 requests/second to respect Scryfall's public API guidance.
    // A bounded retry batch prevents a large collection from exhausting a serverless request window.
    const fallbackBatch = fallbackNames.slice(0, 100);
    await Promise.all(fallbackBatch.map(async (name, index) => {
      await new Promise((resolve) => setTimeout(resolve, index * 130));
      try {
        const response = await fetch("https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(name), {
          headers: { "User-Agent": "Vectra-MTG/0.2", "Accept": "application/json" }, cache: "no-store",
        });
        if (response.ok) {
          const card = await response.json();
          if (card?.name) {
            const old = byName.get(String(card.name).toLowerCase());
            if (!old || (old.prices?.usd == null && old.prices?.usd_foil == null && old.prices?.usd_etched == null)) byName.set(String(card.name).toLowerCase(), card);
          }
        }
      } catch { /* Preserve the original result; unavailable quotes remain explicit. */ }
    }));
    const cards = [...byName.values()];
    const priced = cards.filter((card) => card.prices?.usd != null || card.prices?.usd_foil != null || card.prices?.usd_etched != null).length;
    return NextResponse.json({ cards, diagnostics: { requested: identifiers.length, matched: cards.length, priced, unpriced: cards.length - priced, notFound, namedFallbacks: fallbackBatch.length, fallbackSkipped: Math.max(0, fallbackNames.length - fallbackBatch.length), unpricedNames: cards.filter((card) => card.prices?.usd == null && card.prices?.usd_foil == null && card.prices?.usd_etched == null).map((card) => card.name) } });
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Metadata lookup failed." }, { status: 502 });
  }
}
