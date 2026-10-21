# Changelog

## 0.2.0 - 2026-10-21

- `toolbox.py update`: one command to compare and install upstream releases. The channel is inferred
  from the configured command (bsk self-update, npm `--prefix` install, or venv `pip install
  --upgrade`); `--check` reports without changing anything, `--only` limits the scope.
- BrowserSkill extension tracking: compares the unpacked `manifest.json` with the CLI version,
  downloads the matching `ext-v<version>` zip, swaps the directory, and keeps the previous copy as
  `extension.backup-<timestamp>`. Zip members that escape the target directory are refused.
- `runtime.json` versions are re-read from each tool after an upgrade, so `status` stops reporting
  the version recorded at setup time.
- Dropped the pinned `BSK_AUTO_UPDATE=off` from the local configuration; bsk's own update check is
  left on unless a machine deliberately opts out.
- 37 unit tests.

## 0.1.0 - 2026-10-12

First public release.

- Unified `scripts/toolbox.py` entrypoint: `status`, `run`, `eval-url`, `browser-endpoint`, `sync-file`.
- Owned-browser management: one headless Chromium per machine, reused across Browser-Use and
  BrowserSkill sessions; managed daemon startup and `--no-focus` when the config describes an owned browser.
- `scripts/setup.py` detects WebCLI, BrowserSkill, Browser-Use, Browser-Act and Playwright CLI/MCP,
  writes `runtime.json`, and registers one alias per tool plus one per WebCLI site adapter.
- Interface-first guidance in `docs/interface-first.md`.
- Per-tool usage guides under `references/`.
- Cross-platform unit tests and a GitHub Actions matrix (ubuntu, windows, macos).
