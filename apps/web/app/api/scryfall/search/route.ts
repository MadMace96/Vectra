import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function GET(req: NextRequest) {
  const query = req.nextUrl.searchParams.get("q")?.trim();
  if (!query || query.length < 2) return NextResponse.json({ cards: [] });
  try {
    const response = await fetch("https://api.scryfall.com/cards/autocomplete?q=" + encodeURIComponent(query), {
      headers: { "User-Agent": "Vectra-MTG/0.1" }, cache: "no-store",
      signal: AbortSignal.timeout(7000),
    });
    if (!response.ok) throw new Error("Scryfall card search is temporarily unavailable.");
    const data = await response.json() as { data?: string[] };
    return NextResponse.json({ cards: data.data || [] });
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Card search failed." }, { status: 502 });
  }
}
