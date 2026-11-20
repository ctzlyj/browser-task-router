# Interface automation

Use this guide when calling an interface is the fastest reliable path, especially for bulk structured data.
Do not use it to impose interface discovery on every task: a ready UI action can be faster for a one-off.

## Why interfaces often win for bulk data

- **Structure over pixels.** You get JSON, not a screenshot or a fragile DOM path.
- **Reuse the real session.** Calls made from the page context carry the cookies, headers and tokens the page
  already has, so you do not rebuild authentication.
- **Bulk and resilience.** Paging, retries and partial failures are far easier against an interface than by
  walking a UI.
- **Less breakage.** A stable interface outlives a page layout.

## How to do it

1. **Open the page that owns the data** in the session you want to reuse. The call must originate where the
   session lives.
2. **Find the call.** Watch the network while the page loads or you click the thing you want to automate.
   `browser network` in WebCLI, or the equivalent network view in Playwright, shows method, URL, parameters
   and response.
3. **Call it yourself** and read the JSON back:

   ```bash
   python scripts/toolbox.py eval-url --with webcli --url "https://example.com/api/list?page=1&size=100"
   ```

   Or post a body and inspect the raw response:

   ```bash
   python scripts/toolbox.py eval-url --with webcli --code "const r = await fetch('/api/save', {method:'POST', headers:{'Content-Type':'application/json'}, credentials:'include', body: JSON.stringify({id: 1})}); return {status: r.status, body: await r.text()}"
   ```

4. **Parameterise** what you learned into a small helper or adapter so the next run is a single call.
5. **Verify** by reading the result back, especially for writes.

## When clicking is faster

Not everything is an interface. Keep the UI path for login and one-time setup, for interactions with no
stable endpoint, for actions a single click already does correctly, and for exploring a site you do not know yet.
Do not reverse-engineer an endpoint when a simple UI action will finish and verify the task sooner.

## Practical notes

- A call from the wrong origin will not carry the session. Stay on the owning page.
- A page being reachable does not mean every endpoint is meant for programmatic use; call what the page itself
  calls, with the scope the account actually has.
- Watch rate limits and batch sizes; prefer paging over flooding.
- Keep tokens, cookies and personal data out of scripts, logs and commits.
