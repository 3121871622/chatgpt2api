# Repository working agreements

## Changelog

- All new `CHANGELOG.md` entries are **developer-facing**. Follow
  [`docs/CHANGELOG_STYLE.md`](docs/CHANGELOG_STYLE.md): code paths/symbols,
  tokens/contracts/migrations, test commands and results, compatibility and
  known boundaries. Do not write patrol logs, live-traffic snapshots or
  user-facing marketing copy.
- Keep the release entry factual: separate `Removed / Changed / Added / Fixed`,
  `Verification`, and `Compatibility / Migration`.

## UI

- The default console UI is the **Signal** skin in
  [`web-vue/src/styles/signal.css`](web-vue/src/styles/signal.css), scoped to
  `html[data-palette="default"]`. Design rationale, tokens and audit notes are
  in [`docs/design/signal-ui.md`](docs/design/signal-ui.md).
- Extend existing semantic tokens (`--background`, `--card`, `--primary`,
  `--tone-*`, `--side-*`, `--chart-*`) and the 10/11/12/13/15/17/22/26 px type
  scale instead of adding one-off colours, radii or font sizes.
- Legacy palettes (`jade`, `aurora`, `sakura`, `obsidian`) are intentionally
  preserved in `style.css`; do not regress them when touching shared shell
  markup. `AppShell.vue` navigation grouping (`总览 / 运营 / 系统`) and the
  header eyebrow are shared across all palettes.
- Chart tokens for the Signal skin live in `web-vue/src/lib/chartTheme.ts`.
- Before claiming a UI change is done, run the app/DevTools checks (light,
  dark, 390px mobile, rail, drawer, palette switch) and `design_audit` on the
  rendered page; record deliberate audit exceptions in `docs/design/signal-ui.md`.
