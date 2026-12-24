import { redirect } from "next/navigation";

// Portfolio and bet-tracking workflows are intentionally outside Vectra's three-tab workspace.
export default function PortfolioPage() {
  redirect("/");
}
