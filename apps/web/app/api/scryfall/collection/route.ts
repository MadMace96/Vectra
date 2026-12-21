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

type TcgCsvGroup = { groupId: number; name: string; abbreviation?: string };
type TcgCsvPrice = { productId: number; marketPrice: number | null; subTypeName?: string };
let tcgCsvGroupsCache: { expiresAt: number; groups: TcgCsvGroup[] } | null = null;
const tcgCsvPriceCache = new Map<number, { expiresAt: number; prices: TcgCsvPrice[] }>();
const normalizeSetName = (value: string) => value.toLowerCase().replace(/[^a-z0-9]/g, "");

async function fetchTcgCsv<T>(url: string): Promise<T | null> {
  try {
    const response = await fetch(url, {
      headers: { "User-Agent": "MERX-MTG/0.3", "Accept": "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
    if (!response.ok) return null;
    return await response.json() as T;
  } catch {
    return null;
  }
}

async function supplementTcgCsvPrices(cards: any[]) {
  const candidates = cards.filter((card) =>
    card?.tcgplayer_id != null && Number.isInteger(Number(card.tcgplayer_id)) && card?.set &&
    (!card.prices || card.prices.usd == null || card.prices.usd_foil == null || card.prices.usd_etched == null),
  );
  if (!candidates.length) return { checked: 0, matched: 0, filled: 0 };

  const now = Date.now();
  if (!tcgCsvGroupsCache || tcgCsvGroupsCache.expiresAt < now) {
    const result = await fetchTcgCsv<{ results?: TcgCsvGroup[] }>("https://tcgcsv.com/tcgplayer/1/groups");
    if (result?.results) tcgCsvGroupsCache = { expiresAt: now + 12 * 60 * 60 * 1000, groups: result.results };
  }
  const groups = tcgCsvGroupsCache?.groups || [];
  if (!groups.length) return { checked: candidates.length, matched: 0, filled: 0 };

  const byCode = new Map(groups.filter((group) => group.abbreviation).map((group) => [normalizeSetName(group.abbreviation!), group]));
  const byName = new Map(groups.map((group) => [normalizeSetName(group.name), group]));
  const cardGroups = new Map<number, any[]>();
  for (const card of candidates) {
    const group = byCode.get(normalizeSetName(String(card.set))) || byName.get(normalizeSetName(String(card.set_name || "")));
    if (!group) continue;
    const rows = cardGroups.get(group.groupId) || [];
    rows.push(card);
    cardGroups.set(group.groupId, rows);
  }

  let matched = 0;
  let filled = 0;
  for (const [groupId, groupCards] of cardGroups) {
    let prices = tcgCsvPriceCache.get(groupId);
    if (!prices || prices.expiresAt < now) {
      const result = await fetchTcgCsv<{ results?: TcgCsvPrice[] }>("https://tcgcsv.com/tcgplayer/1/" + groupId + "/prices");
      if (!result?.results) continue;
      prices = { expiresAt: now + 12 * 60 * 60 * 1000, prices: result.results };
      tcgCsvPriceCache.set(groupId, prices);
    }
    const byProduct = new Map<number, TcgCsvPrice[]>();
    for (const price of prices.prices) {
      const rows = byProduct.get(Number(price.productId)) || [];
      rows.push(price);
      byProduct.set(Number(price.productId), rows);
    }
    for (const card of groupCards) {
      const productId = Number(card.tcgplayer_id);
      const records = byProduct.get(productId);
      if (!records?.length) continue;
      matched += 1;
      const next = { ...(card.prices || {}) };
      let changed = false;
      for (const record of records) {
        const market = record.marketPrice;
        if (market == null || !Number.isFinite(Number(market)) || Number(market) <= 0) continue;
        const subtype = String(record.subTypeName || "").toLowerCase();
        const key = subtype.includes("etched") ? "usd_etched" : subtype.includes("foil") ? "usd_foil" : "usd";
        if (next[key] == null) {
          next[key] = String(market);
          changed = true;
        }
      }
      if (changed) {
        card.prices = next;
        card.merx_price_source = "TCGplayer Market Price via TCGCSV";
        card.merx_price_updated_at = new Date().toISOString();
        filled += 1;
      }
    }
    await new Promise((resolve) => setTimeout(resolve, 110));
  }
  return { checked: candidates.length, matched, filled };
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
    const tcgcsv = await supplementTcgCsvPrices(cards);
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
        tcgcsv,
        unpricedNames,
      },
    });
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Metadata lookup failed." }, { status: 502 });
  }
}
