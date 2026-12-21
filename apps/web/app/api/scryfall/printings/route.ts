import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function GET(req: NextRequest) {
  const name = req.nextUrl.searchParams.get("name")?.trim();
  if (!name) return NextResponse.json({ error: "Card name is required." }, { status: 400 });
  try {
    const query = '!"' + name.replace(/"/g, '\\"') + '"';
    const url = "https://api.scryfall.com/cards/search?q=" + encodeURIComponent(query) + "&unique=prints&order=usd&dir=desc";
    const response = await fetch(url, { headers: { "User-Agent": "Vectra-MTG/0.1" }, cache: "no-store" });
    if (!response.ok) throw new Error("Could not retrieve printings from Scryfall (HTTP " + response.status + ").");
    const data = await response.json() as { data?: unknown[] };
    return NextResponse.json({ printings: data.data || [], priceSource: "TCGplayer Market Price via Scryfall", sort: "market-price-desc" });
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Printing lookup failed." }, { status: 502 });
  }
}
