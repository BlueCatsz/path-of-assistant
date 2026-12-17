import type { Metadata } from "next";
import { Cinzel, Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";

const cinzel = Cinzel({
  subsets: ["latin"],
  weight: ["500", "600", "700"],
  variable: "--font-cinzel",
  display: "swap",
});

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Path of Assistant — PoE 2 Build & Mechanics Workspace",
  description:
    "Local-first Path of Exile 2 build workspace with PoB2 & Mobalytics import, interactive passive tree, deterministic item DPS parser, and live wiki grounding.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`dark ${cinzel.variable} ${inter.variable} ${jetbrainsMono.variable}`}
    >
      <body className="bg-[#060506] font-sans text-[#e6dfd7] antialiased selection:bg-[#9a2c2c]/40 selection:text-[#f7ead9]">
        {children}
      </body>
    </html>
  );
}
