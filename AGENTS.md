# Repository working agreements

## Release / GitHub

- Every version update must be committed and pushed to
  `origin/main` (`https://github.com/3121871622/chatgpt2api.git`) and must
  carry a matching `v<VERSION>` tag.
- `.github/workflows/docker-publish.yml` builds and pushes the GHCR image on
  every push to `main`, on `v*` tags, and on manual dispatch. Do not call a
  release finished until the workflow succeeds and the image is pullable
  (`ghcr.io/3121871622/chatgpt2api:<VERSION>` and `:latest`).
- Keep `VERSION`, `pyproject.toml`, `web-vue/package.json` and the
  `CHANGELOG.md` heading on the same version.
- **Version numbering (user policy, 2026-12-26)**: increment the patch digit
  for each update (`2.5.0 → 2.5.1 → … → 2.5.9`), and only then bump the
  minor (`2.5.9 → 2.6.0`). Do not jump minor on every release.
- **Batch the release (user policy, 2026-12-26 later)**: do NOT bump the
  version number for every small change. Finish the whole formal release
  batch (implementation + tests + browser verification), then bump
  `VERSION` / `pyproject.toml` / package versions / `CHANGELOG.md` heading
  once. Keep pending work in the working tree, not in `CHANGELOG.md`; use
  `docs/pending-release-notes.md` until the next version is cut. Do not
  tag or deploy a half-finished batch.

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
