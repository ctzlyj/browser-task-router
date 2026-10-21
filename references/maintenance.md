# Maintenance

Tools change. Keep the router useful by staying honest about versions and state.

## Upstream updates

`toolbox.py update` is the single place that knows how each provider is upgraded:

```bash
python scripts/toolbox.py update --check                 # report only
python scripts/toolbox.py update                         # install what is available
python scripts/toolbox.py update --only browser-skill webcli
```

The channel is inferred from the configured command: `bsk update` for BrowserSkill,
`npm install <pkg>@latest --prefix <root>` for anything launched from `node_modules`, and
`<venv>/python -m pip install --upgrade <pkg>` for a virtualenv console script. After an upgrade
the version is read back from the tool and written into `runtime.json`, so `status` shows what is
actually installed.

A uv-created virtualenv ships without pip; `update` bootstraps it with `ensurepip` before installing.
For pip-installed providers the version is read from `dist-info/METADATA`, because some CLIs print
their harness version from `--version` rather than the package version. A failed upgrade carries
`exit_code` and a bounded `detail` tail of the command output.

The BrowserSkill extension is a separate `ext-v<version>` release. `update` compares the unpacked
`manifest.json` with the CLI version, downloads the matching zip, and swaps the `bsk_extension`
directory, renaming the previous one to `extension.backup-<timestamp>`. A browser that already
loaded the old extension keeps using it until it is reopened.

`--check` reports `unknown` when the upstream channel cannot be reached and `manual` when the
provider does not look like bsk/npm/venv. Both mean "look at this by hand", not "retry blindly".

## When a tool is upgraded

1. `python scripts/toolbox.py update --check` first, then `update` for the providers you want.
2. Run the tests: `python -m unittest discover -s tests -v`.
3. Validate the changed provider with a real read-only call before trusting it for bulk work.
4. Only if a tool moved: `python scripts/setup.py --force`.

## Keep local edits

If you edited a provider guide or adapter, do not let an update overwrite it silently. `toolbox.py sync-file`
does a three-way comparison and either updates, or stages the incoming file as a candidate:

```bash
python scripts/toolbox.py sync-file --target <local> --incoming <new-upstream> \
    --baseline <old-upstream> --candidates <dir>
```

`updated` means the local file matched the baseline and was replaced. `merge_required` means it did not, the
local file is untouched, and the incoming copy is sitting in `<dir>` for you to merge by hand. A local-only
file with no baseline is never replaced.

## Do not

- Do not edit files inside npm or pip package directories; they disappear on upgrade. Keep adapters and
  overlays in your own skills directory.
- Do not update a tool while a write from that tool is unresolved; reconcile the result first.
- Do not overwrite an extension directory while a browser has it loaded; the swap keeps a backup for
  exactly this reason.
- Do not restore an old whole configuration over newer unrelated changes; roll back only what you touched.
