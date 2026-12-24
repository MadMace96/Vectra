export type MoxfieldCardCount = { name: string; quantity: number };
export function normalizeCardCounts(entries: Array<{ name?: unknown; quantity?: unknown }>): MoxfieldCardCount[];
export function extractMoxfieldDeckCards(deck: unknown): MoxfieldCardCount[];
export function extractMoxfieldCollectionCards(data: unknown): MoxfieldCardCount[];
