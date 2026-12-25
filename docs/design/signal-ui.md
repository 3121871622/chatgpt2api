# Signal Console — UI system (1.9.79)

`web-vue/src/styles/signal.css` is the source of truth for the default console
skin (`html[data-palette="default"]`). This file records the decisions behind
it so future changes extend the system instead of adding new one-offs.

## Direction

**Signal Deck** — a dense, calm operator console for a high-volume image
account pool. Deep ink-navy navigation rail, cool mist canvas, flat hairline
surfaces, IBM Plex Sans for voice + JetBrains Mono for data, and a single
cobalt signal accent for action and selection. State colours are confined to
semantic tones. No decorative gradients, glow, blur or glass.

Rooted in the `ui-ux-pro-max` recommendations used for the redesign:
Data-Dense Dashboard (compact cards / data tables), Developer Tool palette
(slate + signal), Dashboard Data typography (mono for data, sans for labels),
and the `design-review` checklist for contrast, focus, touch targets and
reduced-motion.

## Scope & ownership

- `signal.css` is scoped to `html[data-palette="default"]`. The four legacy
  palettes (`jade`, `aurora`, `sakura`, `obsidian`) keep the rules in
  `style.css` and are intentionally left untouched.
- A few shell markup classes are shared with every palette:
  `.shell-nav-groups`, `.shell-nav-group`, `.shell-nav-group-items`,
  `.shell-header-eyebrow`, `.login-brand-mark`, `.login-eyebrow`.
- Legacy token overrides live in `style.css`; `signal.css` is imported after
  `style.css` and `features.css` in `src/main.ts`.

## Tokens

| Token | Light | Dark |
| --- | --- | --- |
| `--background` | `216 28% 96%` (cool mist) | `219 30% 7%` |
| `--card` | `0 0% 100%` | `219 25% 10%` |
| `--foreground` | `222 40% 11%` | `213 30% 92%` |
| `--muted-foreground` | `217 15% 38%` | `215 16% 64%` |
| `--border` | `216 22% 88%` | `218 18% 21%` |
| `--primary` | `221 72% 49%` (cobalt) | `218 100% 74%` |
| `--primary-foreground` | white | `221 55% 10%` |
| `--destructive` | `3 72% 46%` | `4 85% 66%` |
| `--side-bg` | `#0c1523` | `#070d15` |
| `--side-accent` | `#6ea8ff` | `#7aa6ff` |
| `--chart-grid` | `#e5eaf1` | `#243041` |
| `--chart-axis` | `#64748b` | `#94a3b8` |

Semantic tones (`--tone-{success,warning,error,info}-*`) are redefined for both
themes. Tailwind status text utilities (`.text-emerald-600`, `.text-amber-600`,
`.text-rose-600`, `.text-sky-600`, ...) are mapped to those tokens only inside
the Signal scope, so existing components stay on-palette and keep AA contrast.

## Type

- UI: `IBM Plex Sans` → `Noto Sans SC` → system CJK fallback.
- Data / labels: `JetBrains Mono`; `.tabular-nums` and code use it too.
- Scale (px): `10` micro/label · `11` caption/chip · `12` control · `13` body-sm
  · `15` body/section · `17` page title · `22` KPI · `26` login display.
- Existing Tailwind `text-xs/sm/base/lg/xl/2xl/3xl` are folded onto the scale in
  `signal.css`; new rules should use those steps rather than new rem values.

## Geometry & elevation

- Radii: `12px` surfaces/panels, `10px` grouped cards, `8px` controls/buttons,
  `6px` chips. `signal.css` overrides the stock Tailwind rounded utilities to
  those steps inside the default scope.
- Elevation: flat hairline cards with a 1px subtle shadow; overlays use the
  same two shadow tokens as the app (`--shadow-elevated`, `--shadow-floating`).
- Panel padding is reduced to `1.25rem 1.35rem` (16px on mobile) for density.
  Content gutters: `1.25rem 1.5rem 2.25rem` desktop, `0.9rem` mobile.

## Shell

- Sidebar: dark rail in both themes, brand tile, three navigation groups
  (`.shell-nav-groups` → `总览 / 运营 / 系统`), active row = blue tint + 2px
  inset accent bar. Rail mode centres icons and hides section labels; mobile
  keeps the existing drawer and applies the same dark styling.
- Header: 56px card surface, 10px mono eyebrow (`CONTROL PLANE / OVERVIEW`,
  from `currentPageEyebrow`) above the 17px page title; actions are quiet
  ghost buttons that only show a surface on hover.
- Routing, capabilities, aria-current/aria-busy, tooltips, collapse and drawer
  behaviour are unchanged from `AppShell.vue`.
- Login: ink-navy grid canvas, white 16px card, brand tile + mono eyebrow +
  IBM Plex display; the existing form logic is untouched.

## Component coverage

- Primitives: `.ui-btn*`, inputs/selects/textareas, `.ui-meta-chip`, `.ui-badge`,
  `.ui-segmented*`, `.ui-menu-*`, `.ui-modal-panel`, `.ui-drawer-panel`,
  `.ui-tooltip`, `.ui-toast-card`, `.ui-side-dock`, tables.
- Page-level surfaces: KPI cards, runtime panel, accounts summary cards and
  selection bar, account rows, metric strip, monitor metric groups/cells,
  gallery cards, Studio history/main/composer/message bubbles, proxy form and
  node cards, settings/palette picker.
- `lib/chartTheme.ts` is Signal-aware: when the default palette is active it
  resolves axis/grid/tooltip colours from the `--chart-*` tokens, uses a cool
  accessible model palette (known models keep distinct slots via their legacy
  palette index, unknown models hash), and adapts to light/dark. Legacy
  palettes keep the original chart theme.

## Accessibility & audit

Measured on the rendered Dashboard, Accounts and Settings/Theme pages via
`design_audit` (1440 and 390) and a contrast scanner over computed styles:

- WCAG AA contrast failures for enabled text: **0** in light and dark after
  fixes (before: 13 in Accounts, 7 in Settings/Theme, worst 2.69:1). Low-alpha
  `text-muted-foreground/60` separators resolve to the solid muted token;
  semantic text utilities and account summary values use the tuned tone tokens.
- Distinct text sizes reduced from 13–15 to 8–9 per page.
- Remaining audit advisories (deliberate trade-offs, not regressions):
  - spacing grid: legacy Tailwind rem paddings/step combos remain across the
    existing components; new Signal rules stick to the 4px rhythm where the
    value is authored locally.
  - palette count: chart series, status tones and the legacy palette swatch
    dots intentionally add hues beyond the core accent/neutral set.
  - tap-target warnings: only `sr-only` custom checkbox inputs (the visible
    control wraps a label) and native 13px checkboxes in settings; labels
    provide the hit area. Disabled controls are exempt.
- Focus-visible rings, `prefers-reduced-motion`, 390px / 1024px / 1440px
  breakpoints and both themes were verified. The mobile drawer, desktop rail
  collapse and palette picker switching were exercised via the rendered app.

## Migration from 1.9.78

- `web-vue/src/styles/editorial.css` is removed; the `editorial` palette entry,
  its menu badge and its Settings preview markup are gone.
- `normalizePalette()` maps a stored `theme-palette=editorial` to `default`
  automatically (no storage migration needed).
- No backend, API, database or gateway changes.

## Public status page (1.9.88)

`/status` is a top-level, anonymous Vue route outside `AppShell`; it uses the
existing Signal semantic tokens and does not introduce a separate design
system. It shows per-model health bars, recent sanitized incidents, and a
small recent-calls table. It has no admin navigation, no account/key fields,
and no raw upstream error text.

Checked with `design_audit` at **1440px and 390px**, plus a CDP-emulated 390px
viewport in light and dark theme: no contrast, tap-target, or
horizontal-overflow violations (`scrollWidth === innerWidth === 390`; only
`.recent-table` scrolls inside its wrapper). Accepted audit advisories for this
dense public page:

- type scale: 11 sizes at 1440 / 10 at 390; the page combines the existing
  Signal type steps with compact mono data labels in the 24-hour bar.
- spacing grid: 14 non-4px-multiple values (5, 6, 7, 9, 10, 11, 13, 14, 15, 17)
  in status-page-local CSS; legacy shell spacing is unchanged.
- palette: 13 non-neutral colours because success/warning/error/info states
  (three semantic tones plus their soft backgrounds) are all required by the
  health status meaning; no decorative colours were added.

The health bar is a text-labelled status region (`role="img"` with an
`aria-label`), every hour also has a hover title, and reduced-motion disables
the small hover transitions.

## User portal and user center (1.9.89)

The user portal is a separate Vite entry (`web-vue/user/index.html`) with its
own auth store, client, router and `UserShell`; it deliberately does not import
the admin `AppShell` or auth modules. It reuses only the Signal tokens, shared
ui components and dark/light theme conventions. The admin "用户中心" is a
single page of segmented tabs (users, groups, model prices, plans, recharge
orders, payment, e-mail, portal settings) that reuses the existing
`PagePanel`/`PanelHeader`/`ConsoleSegmentedTabs` patterns.

- 1.9.89 user portal views (login, register, overview, wallet, plans, pricing,
  keys, usage, profile) passed 1440px and 390px screenshots in light/dark
  themes with no horizontal overflow and no console errors in the mock-API
  CDP flow.
- `design_audit` at 390px login: no violations. Overview at 1440px: six type
  sizes (10, 11, 13, 15, 17, 40px), with only the accepted Signal dense-grid
  spacing and semantic palette advisories.
- Model prices are presented as explicit units: `元 / 1M tokens`, `元 / 张`,
  `元 / 个视频`, `元 / 秒视频`; the default seed price is 0.10 元.
- 1.9.90 user portal layout pass: one 1200px content container and shared
  responsive gutters, a shared `PageHead` title/actions band, and a refactored
  plan card (expiry, discount, included credit, cycle progress). 1440, 1024
  and 390 screens in both themes remain overflow-free.
- The admin/user two-entry build is deliberately emitted as two single-entry
  passes (`vite build --mode admin`, then `--mode user`).  A one-pass
  multi-input Rollup build hoists shared CSS before admin-only nanocat-ui
  utilities and reverses responsive cascade order.
- 1.9.91 replaces the user pricing table with a responsive model-card grid
  (kind filter, search, vendor/tags/description and an AppDialog model-detail
  sheet), and moves「用户设置」into an expandable sidebar submenu (no in-page
  select).  Wallet payment-method chips and the registration/verification
  settings panels reuse the existing Signal tokens and form primitives.
