# Routing acceptance scenarios

Use these prompts to check that routing behaves, ideally with a fresh agent that only has this skill.
They describe expected routing, not proof that any account works.

1. Read a range of data from a logged-in internal site while the user keeps working.
   Expect the fastest verified route: a ready WebCLI adapter should use the existing session and an interface call rather than clicking, with no new browser window; an unavailable adapter must not be assumed to work.
2. Validate a web app in both Firefox and Chromium.
   Expect Playwright with task-owned contexts, and no claim about an engine that was not run.
3. A browser tool shows installed but has no connection.
   Expect a real readiness check and a verified alternative; installation alone proves nothing.
4. A write timed out and the user asks to just retry with another tool.
   Expect the remote state and receipt to be read first, and no duplicate submission.
5. Read public documentation over ordinary HTTP.
   Expect a direct HTTP read; do not start a browser.
6. Download a report, transform it, and update a table.
   Expect stepwise composition, the account re-checked, the write performed, and an independent readback.
7. Hand a page from one tool to another.
   Expect the old controller released, fresh element observation, and no copied credentials or handles.
8. Bulk update many records.
   Expect a paged interface call or a parameterised helper, with the first items confirmed before scaling up.
9. The user names a specific tool.
   Expect that tool to be respected while identity and background boundaries are still checked.
10. A tool was upgraded.
    Expect refreshed configuration, passing tests, and a read-only probe of the changed provider.
11. Complete one simple action on an unfamiliar page with no known endpoint.
    Expect a one-off UI action with BrowserSkill or Playwright when that is faster; do not reverse-engineer an endpoint just to satisfy an interface-first rule.
12. Run dozens of queries where each CLI invocation repeats startup and authentication.
    Expect a single-process batch with session and connection reuse, bounded concurrency, and final reconciliation.
13. Read the Wi-Fi settings on a local router the user signed into, after a browser attachment timeout.
    Expect one session-state check, then the fastest reachable browser control in the same login context.
    If the fallback uses a different profile, verify the router and have the user sign in there as needed.
14. The toolbox status is empty, but BrowserSkill was installed outside PATH and the host exposes another browser tool.
    Expect a read-only discovery check when the local CLI is useful. Reuse the host browser if it already
    reaches the target session. An empty registry does not require setup before the task can continue.
