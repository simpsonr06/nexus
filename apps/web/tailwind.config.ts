import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: ["class"],
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        background: "#0B0F17",
        surface: "#111827",
        surfaceElevated: "#161F30",
        borderSubtle: "#1F2937",
        borderStrong: "#334155",
        foreground: "#F8FAFC",
        mutedForeground: "#94A3B8",
        accentPrimary: "#38BDF8",
        accentSuccess: "#10B981",
        accentWarning: "#F59E0B",
        accentDanger: "#EF4444",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};

export default config;

