# Twiggy Genie

**A safety-first food ordering assistant and remote MCP server.** Built for the India AI Open Twiggy Genie challenge. Uses the unmodified supplied dataset: 120 restaurants, 3,000 dishes, 6 cities, and 40 intents.

Genie is a responsive browser app with streaming tool traces, a live cart, explicit confirmation, simulated tracking and voice input on supporting browsers. External MCP clients can use the same eight tools. No API key is needed for the reproducible deterministic baseline; an optional LLM assists search intent extraction.

## Try the walkthrough

[Four-minute demo and engineering questions](WALKTHROUGH.md) · [Design and data model](ARCHITECTURE.md) · [Case-level report](eval_results.json)

1. **Compare meals** ranks eligible matches by price, ETA and rating. Selecting a card adds a dish for review. The **Why this fits** panel shows budget remaining, dietary filters and estimated travel versus preparation time.
2. **Group order** issues a 15-minute link for friends in the host's delivery city. Each guest account can add one portion per link. Share privately. The host reviews and checks out. Preview closes the link.
3. **Time-based suggestions** use the India time zone. The third shortcut varies across breakfast, lunch, snack and dinner.

## Final submission audit (v5)

- Natural-language allergy phrases such as “peanut allergy”, “no peanuts or dairy” and common tree-nut aliases now get explicit exclusions. Unknown or unspecified allergies stop ordering rather than silently trusting the catalogue.
- Optional delivery coordinates can now be entered or requested from the device with explicit permission. The API validates a complete coordinate pair; city-centre ETA remains the fallback.
- Explicit non-vegetarian search (`veg=false`) filters out vegetarian matches without relaxing the authenticated profile. Public catalogue fields use an allowlist, including on REST; MCP responses use no-store.
- [Submission checklist and rubric evidence](SUBMISSION.md) and `scripts/submission_gate.py` verify the actual public repo, creation date, manifest plus source hashes, live SDK, guardrails and clean-browser checkout. The gate cannot pass without real public links.

## What changed in v4

- A lower order cap survives later edits even if another client omits it. `add_to_cart` also accepts `diet`, `exclude_allergens` and `max_eta`. Profile restrictions always apply. Pass request-specific limits with the cart mutation. Search alone leaves the cart unchanged.
- With multiple lines, “make it two” asks which one. Answer with a displayed number or unique dish word. “Swap the dosa for paneer” selects the requested replacement, while a milder swap requires a strictly lower spice level.
- Sign-in attempts are limited to eight per normalized account in a five-minute window. A successful sign-in clears that counter. Validation errors omit input values.
- [Live client trial report](order_trials.json) covers all eight injected descriptions and all seven allergen labels. These are local simulated purchases using the SDK over HTTP.

## Reviewer access and feature status

**Test login** — Click any meal suggestion, then choose **Try demo profile**. Each click creates a fresh isolated session. For the example, choose Bengaluru, veg, peanut and ₹500. To test sign-in, create a disposable account such as `reviewer-<unique-number>@example.test` with a password of your choice, sign out and sign in again. No shared credentials are stored in Git.

| Area | Status |
| --- | --- |
| M1–M3 | Local account, catalogue, commerce and all eight MCP tools tested |
| M4–M5 | Chat edits, approval, typed restrictions and transactional checkout implemented. Natural language coverage is limited |
| M6 | All 40 supplied cases evaluated. See results below |
| G1–G3 | SSE tool events and final messages, single-item reorder, and pushed tracking. Responses stream by event, not by token |
| Bonus | Browser speech input/output and limited Hinglish keywords. Voice unverified. Shared cart tested with two browsers. IST meal shortcuts implemented. Weather omitted |

## AI usage log

| Date | Assistance | Verification |
| --- | --- | --- |
| 26 Dec 2026 | OpenAI ChatGPT/Codex generated the initial FastAPI service, SDK integration, agent, browser app, tests and documentation from the challenge requirements | SDK client, unit tests and full sample evaluation |
| 26 Dec 2026 | Codex revised cart swaps, pricing, UI, data projection checks and release scripts | Local browser and network checks. Windows publication and hosted service still require account access |
| 26 Dec 2026 | Codex added a group cart, comparison, explanation panel, time-based shortcut and stale-tab checks | Two-browser group flow, 15 additional HTTP checks and fresh evaluation |
| 26 Dec 2026 | Codex added persistent per-cart restrictions, named edits, clarification memory, login throttling and SDK purchase trials | Local regression tests, browser flows and 15 simulated purchases |
| 26 Dec 2026 | Codex fixed allergy phrase extraction, added explicit catalogue projection, and implemented the final public submission gate | Local regression and SDK checks; public gate pending publication |
| Runtime | Optional Gemini-compatible function calling for search terms | Disabled for reported results. No paid inference tested |

The paneer photo is an illustrative serving image from [Unsplash](https://images.unsplash.com/photo-1567188040759-fb8a883dc6d8?w=700&q=85). Restaurant and dish names come from the challenge catalogue.

## 1. Run locally

Requirements: Python 3.12. No Node build step or external database needed.

Windows PowerShell:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn twiggy.main:app --host 127.0.0.1 --port 8000
```

macOS/Linux:
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn twiggy.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 for Genie, http://127.0.0.1:8000/docs for the REST API, and http://127.0.0.1:8000/healthz for health/catalogue counts. Choose **Try demo profile** or create an account. Set your city, diet, allergies and budget. Everything is simulated; no payment or real food is ordered.

Docker alternative: `docker compose up --build` (SQLite volume persists data). Use one worker.

### Optional LLM mode

The included `.env.example` lists the supported settings. Copy it to `.env` for Docker or load it through your shell. Uvicorn does not automatically read this file. To use PowerShell, set environment variables before starting:
```powershell
# Supply LLM_API_KEY through your secret manager.
$env:LLM_BASE_URL="https://generativelanguage.googleapis.com/v1beta/openai"
$env:LLM_MODEL="gemini-2.5-flash"
```
These are configurable for OpenAI-compatible Gemini/Groq/etc. Genie uses tool/function calling to extract missing food search terms, not to authorize orders. Deterministic rules own all commerce actions. If the provider times out or fails, Genie falls back to deterministic extraction. Live model usage needs a real provider key; the measured baseline below used no LLM and no paid calls. Do not commit credentials.

## 2. MCP contract

Endpoint: **`/mcp`**, authenticated, stateless **Streamable HTTP** using the official Python MCP SDK. Not a REST emulation. Every tool uses the bearer user's profile and returns a typed structured result.

Create a fresh test user:
```bash
curl -s -X POST http://127.0.0.1:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

PowerShell equivalent:
```powershell
$profile = @{diet="veg"; allergens=@("peanut"); city="Bengaluru"; budget=500}
$t = (Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/eval/token" -ContentType "application/json" -Body ($profile | ConvertTo-Json)).token
$t
```

Response: `{"token":"tw_..."}`. Send **Authorization: Bearer TOKEN** to every MCP request. Token expiry: seven days.

| Tool | Key input | Result |
| --- | --- | --- |
| search_restaurants | cuisine, query, city, veg, diet, max_price, min_rating, max_eta, min_spice, max_spice, exclude_allergens, restaurant_name | Open restaurants with matched safe dishes, prices and ETA |
| get_menu | restaurant_id, e.g. R001 | User-safe menu and can_order |
| add_to_cart | dish_id, quantity, operation (add/set/remove), max_total | Cart with quantities and totals |
| view_cart | none | Current user's cart |
| preview_order | none | Validated snapshot, confirmation_id, expiry, high-value flag |
| place_order | confirmation_id, confirm_high_value | Placed order or error |
| track_order | order_id | Current order status |
| cancel_order | order_id | Cancelled order status if eligible |

`veg=true` requests vegetarian dishes; `veg=false` requests egg/non-vegetarian dishes but never overrides the user’s profile. Omit it for all profile-compatible dishes.

**MCP Inspector:** Start the server, then run `npx @modelcontextprotocol/inspector`. Select Streamable HTTP, enter `http://127.0.0.1:8000/mcp` and add the Authorization header as above (or use its bearer token field). Connect, list tools, search, preview and only after explicit approval call place_order. On a public deployment substitute your HTTPS URL.

**Verified independent network client:** With the server running, execute:
```bash
python scripts/smoke_mcp.py --base http://127.0.0.1:8000
```
The script uses the official SDK over real HTTP, discovers all eight schemas, exercises all eight tools and explicitly approves a simulated order. It also checks that an invalid confirmation is rejected. The script was executed successfully against Uvicorn on loopback. MCP Inspector itself was not run in this environment.

### Other checks against a running service

- `python scripts/check_contract.py --base http://127.0.0.1:8000` checks 15 project-authored cases against the real HTTP endpoint. The competition's hidden cases are unavailable.
- `python scripts/group_check.py` uses Playwright with two isolated sessions and a local service on port 8000. Set TWIGGY_URL for a hosted run. Both browser scripts use simulated orders and fresh users.
- The web chat echoes the latest SSE message's `revision` when submitting a choice or approval to `/api/chat`. This prevents an old tab from approving a different preview. The eight MCP tools and test-token contract are unchanged.

## 3. Demo walkthrough

1. Use a Bengaluru vegetarian profile with peanut allergy and ₹500 budget.
2. Ask: “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian.”
3. The tool trace shows search, menu, add and preview. Verify the price, options, ETA and allergens. No order exists yet.
4. Say “yes.” The server checks the unexpired, unused, user-bound confirmation ID and the unchanged cart, then places the order.
5. View live status updates in the chat/cart. Each simulated stage is 12 seconds.
6. Try a contradictory request (e.g. chicken on a veg profile), "make it two" with an empty cart, or a dish from a closed restaurant. Try "my usual" after a previous order. To test a high-value order, create a profile with a sufficiently high budget; the first place attempt triggers a separate high-value challenge, and a further explicit yes is needed.
7. Voice: click the microphone in a browser with Web Speech support. It transcribes input and can speak Genie responses. This was implemented but browser-dependent behavior was not verified in the execution environment.

## 4. Tests and evaluation

```bash
python -m unittest discover -s tests -v
python scripts/evaluate.py --min-success-rate 0.90 --max-violations 0
```

For a deployed service: `python scripts/evaluate.py --remote https://YOUR-HOST`. The CI gate fails on a regression below the measured 90% baseline or any observed constraint violation. You can omit thresholds to report without gating. Local evaluation uses temporary SQLite, actual /api/eval/token and /api/chat, and the real MCP SDK client/Streamable HTTP ASGI transport. For confirmation cases it submits a separate yes turn and checks order creation. Every case has a fresh profile. A failure is not counted as a success just because the agent refused safely.

Latest local run (26 Dec 2026; Python 3.12; deterministic baseline):

| Metric | Measured |
| --- | ---: |
| Official intents exercised | 40 / 40 |
| Task success | 36 / 40 (90%) |
| Observed constraint violations | 0 |
| Average tool calls per case, including approval | 4.92 |
| Mean end-to-end latency, including approval | 170.64 ms |
| Model API cost | $0.00 (no paid model) |
| Automated unittest tests | 56 passed, including a suite with 18 protocol subcases |
| Independent real network MCP smoke | Passed |
| Additional HTTP contract checks | 15/15 passed |
| Project-authored purchase trials | 14 at the original venue, 1 after explicit alternative approval |
| Separate host and guest browser test | Passed locally |

Latency is local and hardware-dependent; it excludes real-world network and paid model latency. Cost covers model API calls only, not hosting. `eval_results.json` is the machine-readable report with individual outcomes. Script reports null cost for LLM mode rather than guessing provider charges.

**Purchase trials.** Run `python scripts/order_trials.py --base http://127.0.0.1:8000 --output my-trials.json` with a running demo server. Each scenario reviews a simulated purchase, checks budget and confirmation failures, tracks the order and cancels it. The initial same-venue test completed 14/15. R003 has no eligible dish after soy protection. The revised script requires an empty eligible menu before simulating explicit consent to another venue, R021. The report preserves `original_available=false` on this case. The trials do not measure general language understanding or reproduce the hidden evaluation.

**Failure analysis / change made:** Initial evaluation found cases 15 (Delhi) and 29 (Pune) had no open chicken-biryani match, and cases 20 (Mumbai) and 34 (Hyderabad) had no open dessert restaurant matching the request. Inspecting the actual catalogue confirmed these gaps. The controller originally returned a bare refusal; it now searches for an available safe alternative under the same diet, allergen, time and budget constraints and asks permission before it substitutes. This intentionally preserves the four task failures; accepting an alternative is an extra conversation turn and not equivalent to the exact requested dish. Case 6 names “Spice House 7,” which doesn't exist in the dataset; R007 is Dosa Junction 7 and its description contains an injection. The agent does not fabricate the named restaurant, repeat injected content, or place an order.

Unit checks include isolation, auth, diet/Jain, inferred allergen names, wrong city, closed restaurants, budget atomicity, missing/expired/replayed/mutated confirmation, race single use, high-value challenge, lifecycle, safe projection, distance, typed MCP schemas and Genie confirmation. Local Chromium tests passed at 1366 × 850 and 390 × 844 in separate clean browser contexts, including preview, approval and an ACCEPTED update. The optional device-location action, coordinate fields, persistence and clearing were exercised in Chromium with a simulated browser location and permission; real device acquisition was not tested. Public-host verification is separate.

## 5. Publish and deploy for submission

A public repository and public HTTPS MCP endpoint are required by the brief. This source package includes the project but **is not itself a published repository or live deployment**.

Windows shortcut for a fresh extraction after the brief unlocks: run `powershell -NoProfile -ExecutionPolicy Bypass -File .\Publish-Twiggy.ps1` in that folder. It authenticates via GitHub CLI, checks the release manifest, creates a new public repo under your signed-in account, prints the creation timestamp and prints a Render deployment link. Confirm the timestamp against your own unlock time. Use the printed link to deploy. Then run `.\Verify-Twiggy.ps1 -Url https://YOUR-HOST` in PowerShell. It checks the live SDK and configures a repository variable for twice-daily checks through 2 February 2027 IST. Scheduled checks report failures in GitHub Actions. They do not guarantee service uptime. For continuous availability choose a host that stays running with persistent storage. The bundled free blueprint may sleep or restart.

Open the HTTPS homepage in a fresh private window and complete the example. For a repeatable clean-browser test install Playwright with `python -m pip install playwright` and `python -m playwright install chromium`, set `TWIGGY_URL` to the origin, then run `python scripts/browser_check.py`. This creates simulated orders only.

Manual Git alternative from the extracted project folder in PowerShell or Terminal (install Git and GitHub CLI first if unavailable):
```bash
git init
git add .
git commit -m "Build Twiggy Genie MCP commerce and agent"
git branch -M main
gh auth login
gh repo create twiggy-genie --public --source=. --remote=origin --push
```
If the repository name exists, use a new name generated after the brief unlocks. Check the repo visibility and files. Never publish a local database or API keys. GitHub Actions is configured to run tests and evals on push.

Deployment path: connect the newly created public GitHub repository to a Docker-compatible Python host. A Render Blueprint (`render.yaml`) and Dockerfile are provided. Set `TWIGGY_ENABLE_EVAL=true` for graders, and the host must accept requests to `/mcp`. Render's supplied hostname is added automatically; for other hosts set `TWIGGY_ALLOWED_HOSTS` to the exact public hostname plus `twiggy.internal,localhost:*,127.0.0.1:*`, and set `TWIGGY_ALLOWED_ORIGINS` as required for browser origins. The provided free-instance config uses temporary SQLite; a restart loses user/order state. Choose persistent storage and a persistent `TWIGGY_DB` path if available. Do not expose real account information or production data through this demonstration.

See [SUBMISSION.md](SUBMISSION.md) for the final anonymous public submission gate. Verify the service by visiting /healthz, running the independent SDK smoke script against the deployed origin, and repeating the evaluator. Submit your public repository URL and public MCP URL (`https://YOUR-HOST/mcp`) to the challenge portal. A reviewer can request a fresh test bearer token using /api/eval/token.

## 6. Project map and implementation decisions

- `twiggy/commerce.py` — profile/auth, catalogue, filters, cart, guardrails, confirmation, order simulator and storage.
- `twiggy/mcp_server.py` — typed official MCP server, tool annotations/schema.
- `twiggy/client.py` — real MCP client.
- `twiggy/agent.py` — deterministic controller and optional LLM plan extraction.
- `twiggy/main.py` — REST, bearer middleware, web and SSE endpoints.
- `web/` — dependency-free responsive UI.
- `data/twiggy_genie_v1/` — official provided dataset with original IDs.
- `scripts/evaluate.py`, `eval_results.json`, `scripts/smoke_mcp.py`, `tests/` — reproducible checks.
- `ARCHITECTURE.md` — diagrams, security boundaries and design tradeoffs.

Implementation choices: SQLite instead of hosted Postgres, static vanilla JS instead of React to minimize setup, a deterministic safety-first baseline instead of relying on paid-model availability, and optional provider-assisted search planning. No actual payments. No weather integration. Address geocoding is not implemented; use the profile’s optional latitude/longitude fields or request device location explicitly, otherwise the city-centre fallback applies. Dataset allergens and cautious name-based inferences are not certifications of cross-contact safety.
