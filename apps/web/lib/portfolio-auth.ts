import { createHmac, timingSafeEqual } from "node:crypto";

export const PORTFOLIO_COOKIE = "vectra_portfolio_session";
const SESSION_TTL_SECONDS = 60 * 60 * 12;

function constantTimeEqual(left: string, right: string): boolean {
  const a = Buffer.from(left);
  const b = Buffer.from(right);
  return a.length === b.length && timingSafeEqual(a, b);
}

function signature(expiresAt: string, secret: string): string {
  return createHmac("sha256", secret).update("vectra-portfolio:" + expiresAt).digest("base64url");
}

export function portfolioAuthConfigured(): boolean {
  const accessKey = process.env.VECTRA_PORTFOLIO_ACCESS_KEY || "";\n  const sessionSecret = process.env.VECTRA_PORTFOLIO_SESSION_SECRET || "";\n  return accessKey.length >= 20 && Buffer.byteLength(sessionSecret) >= 32;
}

export function verifyPortfolioAccessKey(candidate: string): boolean {
  const expected = process.env.VECTRA_PORTFOLIO_ACCESS_KEY;
  return Boolean(expected && candidate && constantTimeEqual(candidate, expected));
}

export function createPortfolioSession(now = Date.now()): { value: string; maxAge: number } {
  const secret = process.env.VECTRA_PORTFOLIO_SESSION_SECRET;
  if (!secret) throw new Error("Portfolio session secret is not configured.");
  const maxAge = SESSION_TTL_SECONDS;
  const expiresAt = String(Math.floor(now / 1000) + maxAge);
  return { value: expiresAt + "." + signature(expiresAt, secret), maxAge };
}

export function verifyPortfolioSession(value: string | undefined, now = Date.now()): boolean {
  const secret = process.env.VECTRA_PORTFOLIO_SESSION_SECRET;
  if (!secret || !value) return false;
  const [expiresAt, suppliedSignature, extra] = value.split(".");
  if (!expiresAt || !suppliedSignature || extra !== undefined) return false;
  const expiry = Number(expiresAt);
  if (!Number.isSafeInteger(expiry) || expiry <= Math.floor(now / 1000)) return false;
  return constantTimeEqual(suppliedSignature, signature(expiresAt, secret));
}
