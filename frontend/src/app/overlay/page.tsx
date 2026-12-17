import type { Metadata } from "next";
import OverlayHUD from "@/components/OverlayHUD";

export const metadata: Metadata = {
  title: "Path of Assistant — In-Game Overlay",
  description:
    "100% ToS-safe Path of Exile 2 Borderless-Windowed Overlay HUD with instant Ctrl+C item comparison, live Client.txt zone/level tracking, and hotkey AI chat.",
};

export default function OverlayPage() {
  return <OverlayHUD />;
}
