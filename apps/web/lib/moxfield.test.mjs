import test from "node:test";
import assert from "node:assert/strict";
import { extractMoxfieldDeckCards, extractMoxfieldCollectionCards } from "./moxfield.mjs";

test("v2 deck payload counts mainboard and commander, excluding sideboard and maybeboard", () => {
  const cards = extractMoxfieldDeckCards({
    name: "Phyrexian",
    mainboard: {
      "Sol Ring": { quantity: 1, card: { name: "Sol Ring" } },
      "Swamp": { quantity: 12, card: { name: "Swamp" } },
    },
    commanders: { "Yawgmoth": { card: { name: "Yawgmoth, Thran Physician" } } },
    sideboard: { "Test Card": { quantity: 4, card: { name: "Test Card" } } },
    maybeboard: { "Maybe Card": { quantity: 2, card: { name: "Maybe Card" } } },
  });
  assert.equal(cards.reduce((sum, card) => sum + card.quantity, 0), 14);
  assert.deepEqual(cards, [
    { name: "Sol Ring", quantity: 1 },
    { name: "Swamp", quantity: 12 },
    { name: "Yawgmoth, Thran Physician", quantity: 1 },
  ]);
});

test("v3 nested boards are read even when a partial legacy mainboard also exists", () => {
  const cards = extractMoxfieldDeckCards({
    mainboard: { "Partial": { quantity: 1, card: { name: "Partial" } } },
    boards: {
      mainboard: { count: 2, cards: {
        "card-a": { quantity: 1, card: { name: "Phyrexian Arena" } },
        "card-b": { quantity: 1, card: { name: "Swamp" } },
      } },
      commanders: { count: 1, cards: {
        "card-c": { quantity: 1, card: { name: "Sheoldred, the Apocalypse" } },
      } },
      sideboard: { count: 1, cards: { "card-d": { quantity: 1, card: { name: "Ignore Me" } } } },
    },
  });
  assert.equal(cards.reduce((sum, card) => sum + card.quantity, 0), 3);
  assert.equal(cards.some((card) => card.name === "Partial"), false);
  assert.equal(cards.some((card) => card.name === "Ignore Me"), false);
});

test("duplicate names across included boards are summed and basic lands remain quantity-aware", () => {
  const cards = extractMoxfieldDeckCards({
    mainboard: { a: { quantity: 8, card: { name: "Swamp" } }, b: { quantity: 1, card: { name: "Sol Ring" } } },
    commanders: { c: { quantity: 1, card: { name: "Swamp" } } },
  });
  assert.deepEqual(cards, [{ name: "Sol Ring", quantity: 1 }, { name: "Swamp", quantity: 9 }]);
});

test("collection rows preserve quantities and reject invalid entries", () => {
  const cards = extractMoxfieldCollectionCards({ data: [
    { quantity: 2, card: { name: "Island" } },
    { quantity: 1, card: { name: "Sol Ring" } },
    { quantity: 0, card: { name: "Invalid" } },
  ] });
  assert.deepEqual(cards, [{ name: "Island", quantity: 2 }, { name: "Sol Ring", quantity: 1 }]);
});
