---
name: "CrowdRaise Design System"
description: "Enterprise fintech design system for CrowdRaise, an AI-powered startup investment platform connecting founders, accredited investors, AI engineers, and administrators."
---

## Overview

CrowdRaise is an enterprise-grade, AI-powered startup investment ecosystem connecting founders, accredited investors, AI agent engineers, and platform administrators. The interface projects institutional trust, financial precision, and calm authority—feeling like a serious capital markets and venture platform rather than a generic SaaS admin template.

The design system uses a **Light Workspace + Deep Navy Anchor** aesthetic: crisp white elevated cards (`#FFFFFF`) resting on a cool slate-tinted canvas (`#F5F7FB`), anchored by Deep Navy (`#0B2850`) navigation sidebars and authentication brand panels. Every workspace (Founder, Investor, Engineer, Admin) shares one cohesive visual language. Dark full-page dashboards are avoided.

### Workspace Architecture & Navigation Rules
- **Sidebar Navigation:** Persistent left rail (`260px` wide on desktop) in Deep Navy (`#0B2850`) with `#FFFFFF` active text, subtle `#153058` active pill fills, and `#19A89A` (Teal) indicator accents. Collapses to a slide-over drawer below `1024px`.
- **Top Navigation Bar:** `64px` high white bar (`#FFFFFF`) with a `1px` bottom border (`#DFE2ED`), housing workspace context/breadcrumbs, global search, notification bell with unread indicator, and user profile menu.
- **Authentication Shell:** Split-screen layout on desktop (`lg:grid-cols-12`): left `5` columns in Deep Navy (`#0B2850`) featuring the CrowdRaise logo, brand introduction, and concise platform capabilities; right `7` columns on `#F5F7FB` centering a clean white form card (`max-w-[480px]`). Stacks vertically on mobile with a compact navy brand header.

### Do's and Don'ts
- **Do** use `tabular-nums` on all currency amounts, equity percentages, verification codes, timestamps, and table columns.
- **Do** pair every status color with an icon or explicit text label so color is never the sole signal.
- **Do** keep forms uncluttered with clear labels, inline validation messages, and verb-led primary buttons.
- **Don't** use dark full-page dashboards, neon glow effects, lightning/pulse animations, or decorative gradients.
- **Don't** expose Admin registration in public Sign Up or Role Selection flows; Admin accounts are provisioned internally and verified via dedicated MFA.

## Colors

The palette preserves CrowdRaise's exact brand colors while pairing them with WCAG AA-compliant semantic and surface tokens for light-mode enterprise interfaces.

- **Deep Navy (`#0B2850`):** Brand anchor, persistent workspace sidebar, and authentication introduction panel.
- **Royal Blue (`#174A80`):** Primary interactive fill for primary buttons, active tabs, and key CTAs.
- **Electric Blue (`#2878D0`):** Inline links, keyboard focus rings, and interactive highlights.
- **Teal (`#19A89A`):** AI-assisted feature accents, milestone progress indicators, and verification highlights.
- **Main Background (`#F5F7FB`):** Primary page canvas behind cards and forms.
- **White Cards (`#FFFFFF`):** Elevated content surfaces, forms, modals, and data tables.
- **Dark Text (`#172B45`):** Primary headings and body copy.

```yaml
colors:
  deep-navy: "#0B2850"
  royal-blue: "#174A80"
  electric-blue: "#2878D0"
  teal: "#19A89A"
  main-background: "#F5F7FB"
  white-cards: "#FFFFFF"
  dark-text: "#172B45"

  primary: "#174A80"
  on-primary: "#FFFFFF"
  primary-hover: "#0B2850"
  primary-container: "#EBF1FF"
  on-primary-container: "#00315D"

  secondary: "#0B2850"
  on-secondary: "#FFFFFF"
  secondary-container: "#ECF0FF"
  on-secondary-container: "#153058"

  tertiary: "#006A61"
  on-tertiary: "#FFFFFF"
  tertiary-container: "#B3FFF3"
  on-tertiary-container: "#003732"

  surface: "#F5F7FB"
  on-surface: "#172B45"
  surface-card: "#FFFFFF"
  surface-muted: "#EDF1FB"
  on-surface-muted: "#4C5F7C"
  surface-navy-hover: "#153058"
  on-navy: "#FFFFFF"
  on-navy-muted: "#AFC7F8"

  outline: "#737781"
  outline-variant: "#DFE2ED"

  success: "#006B5E"
  on-success: "#FFFFFF"
  success-container: "#B5FFF0"
  on-success-container: "#00201C"

  warning: "#904D00"
  on-warning: "#FFFFFF"
  warning-container: "#FFEDE3"
  on-warning-container: "#4D2600"

  error: "#BA1A1A"
  on-error: "#FFFFFF"
  error-container: "#FFEDEA"
  on-error-container: "#690004"
```

## Typography

CrowdRaise pairs **Mulish** for authoritative, geometric headlines with **Instrument Sans** for crisp, high-legibility form labels, tables, and body copy. **Spline Sans Mono** is reserved for OTP/MFA codes, masked ACH routing numbers, contract hashes, and API/agent identifiers.

```yaml
typography:
  display-lg:
    fontFamily: "Mulish"
    fontSize: 40px
    fontWeight: 800
    lineHeight: 48px
    letterSpacing: -0.75px
  display-lg-mobile:
    fontFamily: "Mulish"
    fontSize: 30px
    fontWeight: 800
    lineHeight: 38px
    letterSpacing: -0.5px
  headline-lg:
    fontFamily: "Mulish"
    fontSize: 28px
    fontWeight: 700
    lineHeight: 36px
    letterSpacing: -0.4px
  headline-md:
    fontFamily: "Mulish"
    fontSize: 22px
    fontWeight: 700
    lineHeight: 30px
    letterSpacing: -0.25px
  headline-sm:
    fontFamily: "Mulish"
    fontSize: 18px
    fontWeight: 700
    lineHeight: 26px
    letterSpacing: -0.1px
  title-md:
    fontFamily: "Instrument Sans"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Instrument Sans"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-md:
    fontFamily: "Instrument Sans"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Instrument Sans"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 18px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Instrument Sans"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0.1px
  label-md:
    fontFamily: "Instrument Sans"
    fontSize: 12px
    fontWeight: 600
    lineHeight: 16px
    letterSpacing: 0.2px
  label-sm:
    fontFamily: "Instrument Sans"
    fontSize: 11px
    fontWeight: 600
    lineHeight: 14px
    letterSpacing: 0.3px
  mono-md:
    fontFamily: "Spline Sans Mono"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0.5px
```

## Layout & Spacing

CrowdRaise uses a **12-column responsive grid** on a strict **8px base spacing unit** (with a `4px` half-step for micro-alignments inside inputs and badges).

- **Desktop (`>= 1024px`):** Persistent `260px` Deep Navy sidebar + fluid main content area (`max-w-[1360px]`) with `32px` page padding and `24px` grid gutters.
- **Tablet (`768px – 1023px`):** Collapsible sidebar drawer triggered from the `64px` top bar; 2-column KPI and card grids; `24px` page padding.
- **Mobile (`< 768px`):** Single-column stacked layout, `16px` page padding, `16px` gutters, full-width primary buttons (`min-h-[44px]`).

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 48px
  page-margin: 24px
```

## Elevation & Depth

Hierarchy relies on **tonal surface separation + crisp `1px` borders** (`#DFE2ED`) rather than heavy drop shadows.
- **Base Canvas:** `#F5F7FB` (`bg-surface`).
- **Cards & Form Containers:** `#FFFFFF` (`bg-surface-card`) with `1px solid #DFE2ED` (`border-outline-variant`) and subtle `shadow-sm` (`0 1px 3px rgba(11, 40, 80, 0.06)`).
- **Modals, Popovers & Confirmation Dialogs:** `#FFFFFF` with `shadow-lg` (`0 12px 32px rgba(11, 40, 80, 0.12)`) and a `#0B2850/40` backdrop scrim. No backdrop-blur glassmorphism.

## Shapes

Corners are crisp, structured, and architectural—avoiding overly bubbly pill cards while keeping interactive controls approachable.

```yaml
rounded:
  sm: 6px
  DEFAULT: 8px
  md: 12px
  lg: 16px
  xl: 20px
  full: 9999px
```

- **Buttons & Inputs:** `8px` (`rounded`).
- **Cards, Modals & Tables:** `12px` (`rounded-md`) or `16px` (`rounded-lg`) for primary auth containers.
- **Status Badges & Avatars:** `9999px` (`rounded-full`) for pills/avatars, `6px` (`rounded-sm`) for square tags.

## Motion & Micro-interaction

Motion is crisp, immediate, and strictly functional. Hover and focus transitions complete within `150ms` using `ease-out`. There are no looping animations, pulsing dots, glowing borders, or decorative lightning effects.

```yaml
motion:
  state-change:
    duration: 150ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 200ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 150ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
```

## Voice & Content Strategy

- **Tone:** Direct, transparent, and institutional. Avoid startup hype ("reimagine", "supercharge", "10x"). Speak in concrete financial and operational terms.
- **Capitalization:** Sentence case for headings, form labels, buttons, and navigation items. Title case only for proper nouns (CrowdRaise, ACH, SEC).
- **Button Labels:** Specific verb + outcome (`Create CrowdRaise account`, `Verify 6-digit code`, `Send reset instructions`). Never generic `Submit` or `OK`.
- **Validation & States:**
  - *Error states* explain what happened and how to resolve it (`"Passwords do not match. Re-enter both fields to continue."`).
  - *Empty states* state why nothing is shown and provide a single primary action.
  - *Loading states* disable the trigger button, swap the label to progressive tense (`Verifying account...`), and display a restrained spinner.
  - *Success states* confirm the completed action and present the clear next step.

## Pattern Specifications

- **Buttons:** Primary (`bg-primary text-on-primary hover:bg-primary-hover`), Secondary (`bg-surface-card border border-outline-variant text-on-surface hover:bg-surface-muted`), Tertiary/Ghost (`text-electric-blue hover:bg-primary-container`), Destructive (`bg-error text-on-error`).
- **Form Fields:** `44px` minimum height, `1px solid #DFE2ED` border, `#2878D0` focus ring (`ring-2 ring-electric-blue/20 border-electric-blue`), inline error state (`border-error bg-error-container/30 text-error`), helper text below input, password visibility toggle, and 4-segment password strength meter.
- **KPI Cards & Data Tables:** Top-aligned KPI cards with label, `tabular-nums` primary figure, and semantic trend badge. Data tables feature `#EDF1FB` sticky headers, `1px` row dividers, filter bar with search + status select, and right-aligned numeric columns.
- **Progress Bars & Charts:** Horizontal milestone release bars using `#19A89A` (Teal) on `#EDF1FB` tracks; held-funds vs. released-funds breakdown bars using `#174A80` and `#19A89A`.
- **Status Badges & Notifications:** Semantic pill badges (`Verified`, `Pending`, `Held in Escrow`, `Restricted`, `Suspended`) with leading icon/dot; inline banners and toast notifications with dismiss action.
- **Modals & Confirmation Dialogs:** Centered `#FFFFFF` dialog (`max-w-[460px]`), clear title, concise consequence copy, and explicit cancel + confirm action pair.

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Alert** → `@components/alert.html` — `alert-info`
- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Modal** → `@components/modal.html` — `modal-standard`, `modal-alert`, `modal-drawer`
- **Table** → `@components/table.html` — `table-standard`, `table-interactive`, `table-selectable`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
