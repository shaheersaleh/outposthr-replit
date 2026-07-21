import { headers } from "next/headers";
import "./globals.css";
export async function generateMetadata() {
    const requestHeaders = await headers();
    const host = requestHeaders.get("x-forwarded-host") ?? requestHeaders.get("host") ?? "localhost:3000";
    const protocol = requestHeaders.get("x-forwarded-proto") ?? (host.startsWith("localhost") ? "http" : "https");
    const origin = `${protocol}://${host}`;
    return {
        title: "OutpostHR — BambooHR Candidate Scoring",
        description: "Score BambooHR candidates inside the Hiring workflow without adding a separate HR dashboard.",
        icons: {
            icon: [{ url: "/favicon.png", sizes: "512x512", type: "image/png" }],
            shortcut: "/favicon.png",
            apple: "/logofinal.png",
        },
        openGraph: {
            title: "OutpostHR — BambooHR-native candidate scoring.",
            description: "A processing layer for BambooHR Hiring pages.",
            type: "website",
            images: [{ url: `${origin}/og.png`, width: 1200, height: 630, alt: "Outpost career intelligence interface" }],
        },
        twitter: {
            card: "summary_large_image",
            title: "OutpostHR — BambooHR-native candidate scoring.",
            description: "A processing layer for BambooHR Hiring pages.",
            images: [`${origin}/og.png`],
        },
    };
}
export default function RootLayout({ children, }) {
    return (<html lang="en" data-scroll-behavior="smooth">
      <body>
        {children}
      </body>
    </html>);
}
