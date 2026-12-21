import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function POST(req: NextRequest) {
  try {
    const body = await req.json() as { names?: string[]; ids?: string[] };
    const names = [...new Set((body.names || []).filter((n) => typeof n === "string" && n.trim()).map((n) => n.trim()))];
    const ids = [...new Set((body.ids || []).filter((id) => typeof id === "string" && id.trim()).map((id) => id.trim()))];
    const identifiers = [...ids.map((id) => ({ id })), ...names.map((name) => ({ name }))];
    if (!identifiers.length) return NextResponse.json({ cards: [] });
    const resolved: unknown[] = [];
    for (let i = 0; i < identifiers.length; i += 75) {
      const batch = identifiers.slice(i, i + 75);
      const response = await fetch("https://api.scryfall.com/cards/collection", {
        method: "POST",
        headers: { "Content-Type": "application/json", "User-Agent": "Vectra-MTG/0.1" },
        body: JSON.stringify({ identifiers: batch }),
        cache: "no-store",
      });
      if (!response.ok) throw new Error("Scryfall card metadata lookup failed (HTTP " + response.status + ").");
      const data = await response.json() as { data?: unknown[] };
      resolved.push(...(data.data || []));
      if (i + 75 < identifiers.length) await new Promise((resolve) => setTimeout(resolve, 110));
    }
    return NextResponse.json({ cards: resolved });
  } catch (error) {
    return NextResponse.json({ error: error instanceof Error ? error.message : "Metadata lookup failed." }, { status: 502 });
  }
}
