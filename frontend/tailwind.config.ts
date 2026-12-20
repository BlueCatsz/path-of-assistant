import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        obsidian: {
          950: "#08090c",
          900: "#0e1015",
          850: "#14171f",
          800: "#1b1f2a",
          700: "#282e3d",
        },
        gold: {
          300: "#e8cf9b",
          400: "#dfba78",
          500: "#b8904a",
          600: "#8a6b31",
        },
        crimson: {
          500: "#b83737",
          600: "#922828",
        },
      },
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "-apple-system", "sans-serif"],
        display: ["var(--font-cinzel)", "Georgia", "Cambria", "serif"],
        serif: ["var(--font-cinzel)", "Georgia", "Cambria", "serif"],
        mono: ["var(--font-mono)", "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};

export default config;
