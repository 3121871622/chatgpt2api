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
