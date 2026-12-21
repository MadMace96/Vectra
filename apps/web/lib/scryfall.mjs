const BASIC_LANDS = new Set([
  "plains", "island", "swamp", "mountain", "forest", "wastes",
  "snow-covered plains", "snow-covered island", "snow-covered swamp",
  "snow-covered mountain", "snow-covered forest",
]);

export function buildScryfallIdentifiers(ids = [], names = []) {
  const validIds = [...new Set(ids.filter((value) => typeof value === "string" && value.trim()).map((value) => value.trim()))];
  const validNames = [...new Set(names.filter((value) => typeof value === "string" && value.trim()).map((value) => value.trim()))];
  // Exact printing IDs are authoritative when available. Names remain available
  // for the bounded fallback pass, without doubling the collection request.
  return validIds.length ? validIds.map((id) => ({ id })) : validNames.map((name) => ({ name }));
}

export function findUnpricedFallbackNames(names = [], byName = new Map()) {
  return [...new Set(names.filter((value) => typeof value === "string" && value.trim()).map((value) => value.trim()))]
    .filter((name) => {
      if (BASIC_LANDS.has(name.toLowerCase())) return false;
      const prices = byName.get(name.toLowerCase())?.prices || {};
      return prices.usd == null && prices.usd_foil == null && prices.usd_etched == null;
    });
}

export const MAX_NAMED_FALLBACKS = 15;
