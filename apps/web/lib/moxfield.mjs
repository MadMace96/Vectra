export function normalizeCardCounts(entries) {
  const counts = new Map();
  for (const entry of entries) {
    const name = String(entry?.name || "").trim();
    const quantity = Number(entry?.quantity ?? 1);
    if (!name || !Number.isSafeInteger(quantity) || quantity < 1) continue;
    counts.set(name, (counts.get(name) || 0) + quantity);
  }
  return [...counts.entries()]
    .map(([name, quantity]) => ({ name, quantity }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

function readBoard(board) {
  if (!board || typeof board !== "object") return [];
  const cards = board.cards && typeof board.cards === "object" ? board.cards : board;
  const rows = Array.isArray(cards) ? cards : Object.entries(cards).map(([key, value]) => ({ key, ...value }));
  return rows.map((row) => ({
    name: row?.card?.name || row?.name || row?.key || "",
    quantity: row?.quantity ?? 1,
  }));
}

/** Read only the actual deck: mainboard + commander(s). Sideboard and maybeboard are intentionally excluded. */
export function extractMoxfieldDeckCards(deck) {
  const entries = [];
  const boards = deck?.boards;
  if (boards && typeof boards === "object") {
    entries.push(...readBoard(boards.mainboard));
    entries.push(...readBoard(boards.commanders));
  } else {
    entries.push(...readBoard(deck?.mainboard));
    entries.push(...readBoard(deck?.commanders));
  }
  return normalizeCardCounts(entries);
}

export function extractMoxfieldCollectionCards(data) {
  const rows = Array.isArray(data?.data) ? data.data : Array.isArray(data?.cards) ? data.cards : null;
  if (!rows) throw new Error("Moxfield returned an unexpected collection format; its endpoint may have changed.");
  return normalizeCardCounts(rows.map((row) => ({
    name: row?.card?.name || row?.name || "",
    quantity: row?.quantity ?? 0,
  })));
}
