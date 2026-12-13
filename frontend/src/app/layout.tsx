import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "PoE 2 Build & Mekanik Rehberi",
  description:
    "Gemini 4 Neon, poe2wiki.net ve PoE 2 Pasif Ağacı destekli canlı Path of Exile 2 build asistanı.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="tr" className="dark">
      <body className="bg-[#060506] text-[#dfd8cf] antialiased selection:bg-[#9e2b2b]/40 selection:text-[#f5e7d3]">
        {children}
      </body>
    </html>
  );
}
