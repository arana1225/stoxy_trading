import type { Metadata } from "next";
import { DashboardShell } from "@/components/dashboard-shell";

export const metadata: Metadata = {
    title: "Stoxy — Model Dashboard",
    description: "Decision intelligence for model trust, failure detection, and retraining pressure.",
};

export default function DashboardPage() {
    return <DashboardShell />;
}
