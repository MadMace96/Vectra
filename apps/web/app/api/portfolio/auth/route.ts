import { NextRequest, NextResponse } from "next/server";
import { createPortfolioSession, portfolioAuthConfigured, PORTFOLIO_COOKIE, verifyPortfolioAccessKey, verifyPortfolioSession } from "@/lib/portfolio-auth";

export const runtime = "nodejs";

export async function GET(request: NextRequest) {
  if (!portfolioAuthConfigured()) {
    return NextResponse.json({ authenticated: false, configured: false, error: "Portfolio privacy is not configured. Add VECTRA_PORTFOLIO_ACCESS_KEY and VECTRA_PORTFOLIO_SESSION_SECRET to the Vercel project environment." }, { status: 503 });
  }
  const authenticated = verifyPortfolioSession(request.cookies.get(PORTFOLIO_COOKIE)?.value);
  return NextResponse.json({ authenticated, configured: true });
}

export async function POST(request: NextRequest) {
  if (!portfolioAuthConfigured()) {
    return NextResponse.json({ error: "Portfolio privacy is not configured on the server." }, { status: 503 });
  }
  let body: { accessKey?: string };
  try { body = await request.json(); } catch { return NextResponse.json({ error: "Enter your portfolio access key." }, { status: 400 }); }
  if (!verifyPortfolioAccessKey(typeof body.accessKey === "string" ? body.accessKey : "")) {
    return NextResponse.json({ error: "Invalid portfolio access key." }, { status: 401 });
  }
  const session = createPortfolioSession();
  const response = NextResponse.json({ authenticated: true });
  response.cookies.set(PORTFOLIO_COOKIE, session.value, {
    httpOnly: true, secure: process.env.NODE_ENV === "production",
    sameSite: "strict", path: "/api/portfolio", maxAge: session.maxAge,
  });
  return response;
}

export async function DELETE() {
  const response = NextResponse.json({ authenticated: false });
  response.cookies.set(PORTFOLIO_COOKIE, "", { httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "strict", path: "/api/portfolio", maxAge: 0 });
  return response;
}
