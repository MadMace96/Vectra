import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";

export async function GET(request: NextRequest) {
  const apiUrl = process.env.VECTRA_API_URL;
  const token = process.env.VECTRA_API_TOKEN;
  if (!apiUrl || !token) {
    return NextResponse.json({ error: "Persistent market analysis is not connected yet." }, { status: 503 });
  }
  const days = request.nextUrl.searchParams.get("days") || "365";
  const limit = request.nextUrl.searchParams.get("limit") || "200";
  const includeBreakoutBacktest = request.nextUrl.searchParams.get("include_breakout_backtest") === "true" ? "true" : "false";
  try {
    const response = await fetch(
      apiUrl.replace(/\/$/, "") + "/api/v1/market/evaluation?days=" + encodeURIComponent(days) + "&limit=" + encodeURIComponent(limit) + "&include_breakout_backtest=" + includeBreakoutBacktest,
      { headers: { "X-Vectra-Token": token, Accept: "application/json" }, cache: "no-store" },
    );
    const result = await response.json();
    return NextResponse.json(result, { status: response.status });
  } catch {
    return NextResponse.json({ error: "Could not connect to MERX model evaluation." }, { status: 502 });
  }
}
