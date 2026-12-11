---
name: browser-task-router
description: "One router for browser and interface automation: WebCLI, Tencent BrowserSkill, Browser-Use, Browser-Act and Playwright CLI/MCP, selecting the fastest reliable path for each task. Use when a task needs a logged-in website, internal HTTP interface, scraping, downloads/uploads, bulk operations, cross-browser tests or a workflow spanning several browser tools."
metadata:
  short_description: "Route browser + interface automation across WebCLI, BrowserSkill, Browser-Use, Browser-Act and Playwright"
---

# Browser + interface router

Interpret the goal yourself and pick or combine capabilities. The user describes a goal, not a tool.
Choose the fastest reliable path for the actual task; do not default to WebCLI, interface calls or UI
clicking. Optimize end-to-end completion time: discovery, authentication, startup, execution, verification
and recovery. A ready session or validated helper usually beats building a new path.
This is a toolbox, not a whitelist or a task ceiling: add task-local helpers when they fit.

## Start with a usable session

Check the tools exposed in the current host first, including built-in browser control and connectors.
If a local tool is needed, run `python scripts/setup.py --check` to find existing entrypoints without
launching them or writing configuration. `python scripts/toolbox.py status` checks registered commands;
`{}` means the configuration has no providers. Read [providers](references/providers.md) for setup.

Before using an authenticated site, verify the browser or profile, target host, and account with a
small read. An installed command, visible extension, or successful public page does not verify that login.

## Pick the right capability

| Goal | Fastest suitable path |
| --- | --- |
| Static or public HTTP content | Plain HTTP request; do not start a browser |
| Validated adapter or known site interface, bulk structured read/write | **WebCLI adapter** or a task-local HTTP helper, reusing the real session |
| Many queries where repeated CLI startup dominates | Batch in a **single process**, with connection reuse and bounded concurrency |
| A one-off UI action with no known endpoint | **BrowserSkill** for an existing observed session, or **Playwright** for a task-owned deterministic run |
| Explore an unknown site or multi-step navigation | **Browser-Use** or **Playwright**, whichever already has a usable session and needs less discovery |
| Skill-driven actions, local or remote/cloud browser modes | **Browser-Act** |
| Deterministic UI tests, tracing, network inspection, MCP clients | **Playwright CLI / MCP** |
| Borrow a user-controlled browser tab, human handoff, live observation | **BrowserSkill** |
| Native app or browser controls that the available browser tools cannot reach | Host **Computer Use** |

Choose by total time, not ideology. Interface calls usually win for bulk structured data; a visible click can
win for a one-off UI action with no known endpoint. Do not reverse-engineer an endpoint merely to avoid a
click, and do not replay clicks for bulk data merely to avoid using an interface. When several queries would
repeat CLI startup and authentication, run them in a single process instead. See `docs/interface-first.md`
for interface discovery when that is the faster path.

## Compose across tools without losing state

- Carry context forward: goal, step, site, verified account, read/write intent, owning tool, owned tab or
  session, and where results or receipts are saved. Pass URLs, ids, structured output and files between steps.
- One controller per tab at a time. Before handing off, stop or release the old controller, then re-observe with
  the new tool and re-check identity. Browser element handles, debugger sessions and profile state do not travel.
- Keep the user's own browser and tabs alone unless they asked for them; prefer a task-owned session. Do not
  restart the user's browser or flip its debug settings silently.
- Prefer reusing an existing logged-in session over copying credentials or profiles around.

## Matters that actually bite

- After a connection or attachment timeout, inspect session state once. Retry when the observation identifies
  a recoverable cause; otherwise release the controller and try a verified alternative. If the user chose a
  specific tool or signed-in profile, preserve that choice when recovering.
- If a write times out or the response is lost, the result is unknown: read the remote state and the receipt
  before trying again. Switching tools is not permission to replay, and a login or permission error is not a
  reason to route around it with a different tool.
- Credentials, tokens and personal profile data stay out of source, tests, logs, docs, screenshots, commits and
  replies. Do not paste a raw cookie into a script just because it is convenient.

## Finish clean

Say which steps ran, which tool handled each one, and what is still unverified. Close only tabs and sessions
this task opened. Keep receipts and user data. A public-page smoke test only proves control of that test
profile, not access to a real account.

## References

- `references/providers.md` - install links, entrypoints and status checks for every tool.
- `references/webcli.md`, `references/browser-skill.md`, `references/browser-use.md`,
  `references/browser-act.md`, `references/playwright-cli.md`, `references/playwright-mcp.md` - per-tool usage.
- `docs/interface-first.md` - how to automate through a site's own interfaces instead of the UI.
- `docs/routing-scenarios.md` - acceptance prompts for checking that routing behaves.
- `references/maintenance.md` - keeping the router and its tools in sync.
