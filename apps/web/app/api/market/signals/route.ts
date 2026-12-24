import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function GET(request: NextRequest) {
  const apiUrl = process.env.VECTRA_API_URL;
  const token = process.env.VECTRA_API_TOKEN;
  if (!apiUrl || !token) {
    return NextResponse.json({ error: "Persistent market analysis is not connected yet." }, { status: 503 });
  }
  const limit = request.nextUrl.searchParams.get("limit") || "15";
  const days = request.nextUrl.searchParams.get("days") || "90";
  try {
    const headers = { "X-Vectra-Token": token, Accept: "application/json" };
    const base = apiUrl.replace(/\/$/, "");
    const [signalsResponse, researchResponse] = await Promise.all([
      fetch(base + "/api/v1/market/signals?limit=" + encodeURIComponent(limit) + "&days=" + encodeURIComponent(days), { headers, cache: "no-store" }),
      fetch(base + "/api/v1/market/research-candidates?limit=100", { headers, cache: "no-store" }),
    ]);
    const result = await signalsResponse.json();
    if (!signalsResponse.ok) return NextResponse.json(result, { status: signalsResponse.status });
    const research = researchResponse.ok ? await researchResponse.json() : { candidates: [] };
    return NextResponse.json({
      ...result,
      research_candidates: Array.isArray(research.candidates) ? research.candidates : [],
      research_candidate_count: research.count || 0,
    });
  } catch {
    return NextResponse.json({ error: "Could not connect to MERX market analysis." }, { status: 502 });
  }
}
