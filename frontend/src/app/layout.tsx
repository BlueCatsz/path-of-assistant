import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "PoE 2 Build & Mechanics Oracle",
  description:
    "Live Path of Exile 2 build advisor powered by Gemini 4 Neon (via agy CLI), poe2wiki.net, and the PoE 2 Passive Skill Tree.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="bg-[#060506] text-[#dfd8cf] antialiased selection:bg-[#9e2b2b]/40 selection:text-[#f5e7d3]">
        {children}
      </body>
    </html>
  );
}
