# BrowserSkill (Tencent)

Upstream: https://github.com/Tencent/BrowserSkill

BrowserSkill connects to a browser you can observe and, when needed, take over by hand. It suits live
observation, human handoff and cases where you want the user watching the same session.

## Check it

```bash
python scripts/toolbox.py status browser-skill
python scripts/setup.py --check --only browser-skill
```

## Basic session

```bash
python scripts/toolbox.py run browser-skill -- browsers
python scripts/toolbox.py run browser-skill -- --scope <task-name> open https://example.com --browser <browser-id>
python scripts/toolbox.py run browser-skill -- --scope <task-name> sync
python scripts/toolbox.py run browser-skill -- --scope <task-name> close
```

Keep the same scope for the task. Confirm that the browser and profile match the requested login. Use the
observed element references within that scope and refresh them with `sync` after a human handoff or timeout.

If a daemon or connection is missing, start it deliberately and only once: probe status first, confirm nothing
is already running, then start. A live but unresponsive daemon is a signal to read its logs, not a reason to
start a second one.

## Habits

- Do not grab default focus or borrow the user's working tab unless they asked; prefer a task-owned session.
- Do not disable confirmation or safety settings to make a step go faster.
- Stop only the session you started, and only after checking it is yours.
