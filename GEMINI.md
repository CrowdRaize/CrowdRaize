# CrowdRaise — Antigravity Project Rules

These rules govern all frontend and product-interface work in CrowdRaise (`apps/web/`).

## 1. Autonomous Skill Routing

- **Frontend / UI / Landing / Dashboard work:** Always read and apply `.agents/skills/cinematic-ui/SKILL.md` (use **App Mode** for signed-in workspaces and **Site Mode** with `treatment.md` for marketing/landing pages) and `.agents/skills/unslop/SKILL.md` (9-pass craft audit).
- **UI Verification:** Always read and apply `.agents/skills/browser-testing/SKILL.md`, `.agents/skills/playwright-testing/SKILL.md`, and `.agents/skills/verification-before-completion/SKILL.md` before claiming any UI change is complete.
- **Read-Before-Write & Honest Reporting:** Read target files and [Design.md](Design.md) before editing. Never claim tests, builds, or browser checks passed unless executed after the final edit.

## 2. Zero AI-Slop Directive

- **No generic AI templates:** Never use violet/indigo gradients, neon glows, dark full-page SaaS dashboards, emoji decorations in UI chrome, lorem ipsum, or fake placeholder metrics.
- **Explicit unconfigured/pending states:** Mark unbuilt or pending capabilities honestly rather than fabricating numbers or statuses.
- **Context-First & Token Precedence:** CrowdRaise's brand tokens and rules in [Design.md](Design.md) and `apps/web/tailwind.config.ts` override any generic skill defaults.

## 3. CrowdRaise Visual & Engineering Standards

- **Palette:** Light Workspace (`#F5F7FB` canvas, `#FFFFFF` cards, `#EDF1FB` muted surfaces, `#DFE2ED` hairline borders) anchored by Deep Navy (`#0B2850`), Royal Blue (`#174A80`) primary actions, Electric Blue (`#2878D0`) focus/links, and Teal (`#19A89A` / `#006A61`) AI & milestone verification accents.
- **Typography & Numerals:** `Mulish` (display/headline), `Instrument Sans` (UI/body/labels), `Spline Sans Mono` (codes/IDs/ledger refs). Always apply `tabular-nums` to currency amounts, equity percentages, verification codes, timestamps, and table columns.
- **Accessibility & Motion:** Pair every status color with an icon or explicit text label. Respect `prefers-reduced-motion: reduce`.
- **Verification Gate:** Every frontend change must pass `cd apps/web && npm run typecheck && npm run build && npm test`, plus real browser inspection across `1440×900`, `1366×768`, `768×1024`, and `390×844` viewports.
