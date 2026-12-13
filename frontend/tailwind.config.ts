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
          300: "#e2ca96",
          400: "#c8a86b",
          500: "#ad8946",
          600: "#8a6b31",
        },
        crimson: {
          500: "#b83b3b",
          600: "#8f2d2d",
        },
      },
      fontFamily: {
        display: ["Georgia", "Cambria", "Times New Roman", "serif"],
      },
    },
  },
  plugins: [],
};

export default config;
