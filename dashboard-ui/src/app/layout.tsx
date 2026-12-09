import type { Metadata } from "next";
import { IBM_Plex_Sans, Space_Grotesk } from "next/font/google";
import { AuthProvider } from "@/lib/auth-context";

import "./globals.css";

const bodyFont = IBM_Plex_Sans({
    subsets: ["latin"],
    weight: ["400", "500", "600"],
    variable: "--font-body",
});

const displayFont = Space_Grotesk({
    subsets: ["latin"],
    weight: ["500", "700"],
    variable: "--font-display",
});

export const metadata: Metadata = {
    title: "STOXY Dashboard",
    description: "Decision intelligence dashboard for STOXY model reliability.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
    return (
        <html lang="en">
            <body className={`${bodyFont.variable} ${displayFont.variable}`}>
                <AuthProvider>{children}</AuthProvider>
            </body>
        </html>
    );
}