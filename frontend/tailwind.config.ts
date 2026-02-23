import type { Config } from "tailwindcss";

export default {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        sidebar: {
          bg: "var(--sidebar-bg)",
          hover: "var(--sidebar-hover)",
          border: "var(--sidebar-border)",
          text: "var(--sidebar-text)",
          "text-muted": "var(--sidebar-text-muted)",
        },
        main: {
          bg: "var(--main-bg)",
          text: "var(--main-text)",
        },
        input: {
          bg: "var(--input-bg)",
          border: "var(--input-border)",
        },
        accent: {
          DEFAULT: "var(--accent)",
          hover: "var(--accent-hover)",
        }
      },
      transitionProperty: {
        'width': 'width',
        'spacing': 'margin, padding',
      }
    },
  },
  plugins: [],
} satisfies Config;
