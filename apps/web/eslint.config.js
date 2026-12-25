import js from "@eslint/js";
import ts from "typescript-eslint";
export default ts.config(js.configs.recommended, ...ts.configs.recommended, {
  files: ["src/**/*.{ts,tsx}"],
  languageOptions: {
    globals: {
      window: "readonly",
      document: "readonly",
      URLSearchParams: "readonly",
      navigator: "readonly",
      HTMLDivElement: "readonly",
      HTMLButtonElement: "readonly",
      HTMLElement: "readonly",
      HTMLAnchorElement: "readonly",
      HTMLInputElement: "readonly",
      KeyboardEvent: "readonly",
    },
  },
  rules: { "@typescript-eslint/no-explicit-any": "error" },
});
