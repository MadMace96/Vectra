import test from "node:test";
import assert from "node:assert/strict";
import { buildScryfallIdentifiers, findUnpricedFallbackNames } from "./scryfall.mjs";

test("prefers exact printing IDs and avoids duplicate name requests", () => {
  assert.deepEqual(buildScryfallIdentifiers(["abc", "abc"], ["Sol Ring", "Island"]), [{ id: "abc" }]);
});
test("uses names when no exact printing IDs exist", () => {
  assert.deepEqual(buildScryfallIdentifiers([], [" Sol Ring ", "Sol Ring"]), [{ name: "Sol Ring" }]);
});
test("only requests fallbacks for unpriced non-basic cards", () => {
  const byName = new Map([
    ["sol ring", { prices: { usd: "1.00" } }],
    ["island", { prices: {} }],
  ]);
  assert.deepEqual(findUnpricedFallbackNames(["Sol Ring", "Island", "Plains", "Rhystic Study"], byName), ["Rhystic Study"]);
});
test("does not silently cap the fallback list for larger collections", () => {
  const names = Array.from({ length: 40 }, (_, index) => "Card " + index);
  assert.equal(findUnpricedFallbackNames(names).length, 40);
});
