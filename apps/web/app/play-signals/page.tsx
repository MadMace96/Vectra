import { redirect } from "next/navigation";

// Market adoption evidence is surfaced within the Spec dashboard, not as a separate workspace.
export default function PlaySignalsPage() {
  redirect("/");
}
