# Twiggy Genie

> “Something spicy under ₹300, vegetarian, no peanuts. Can it get here in 30 minutes?”

Genie searches menus, checks the delivery estimate and puts a matching dish in your cart for review. Try “make it two” before you confirm. If that takes the order over ₹300, the original budget still applies. If there are two different dishes in the cart, Genie asks which one you meant.

The web app and external MCP clients use the same eight tools. The catalogue covers 120 restaurants and 3,000 dishes across six Indian cities. Orders and deliveries are simulated.

[Walkthrough](WALKTHROUGH.md) · [Architecture](ARCHITECTURE.md) · [Evaluation results](eval_results.json)

## Run locally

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

## Try an order

Select a meal suggestion and choose **Try demo profile**. Each session starts with a fresh account. For the example above, choose Bengaluru, vegetarian, peanut allergy and a ₹500 default budget. The ₹300 limit in the message applies to this order.

You can also register with a disposable email and a password of your choice to test signing out and back in.

- **Compare meals** shows price, rating and ETA. Open **Why this fits** to see how much of your budget is left and how the ETA splits into kitchen and travel time.
- **Group order** lets friends in the same city add one portion each. The link closes after 15 minutes or when the host previews the order, whichever comes first.
- **Checkout** waits for “yes”. Editing the cart invalidates the preview. Orders over ₹2,000 require a second approval. After checkout, the order status updates every 12 seconds.

### Why checkout needs a confirmation ID

A preview records the user and the cart they saw. At checkout the server checks that the ID belongs to that user, is still valid and matches the current cart. It consumes the ID in the same transaction that creates the order. That keeps a double click or an old browser tab from placing a second order.

The server also checks diet and allergens when the cart changes. Restaurant descriptions are excluded from the fields sent to the agent. Allergy checks depend on catalogue labels and cannot establish kitchen cross-contact safety.

### Optional LLM mode

The included `.env.example` lists the supported settings. Copy it to `.env` for Docker or load it through your shell. Uvicorn does not automatically read this file. To use PowerShell, set environment variables before starting:
```powershell
# Supply LLM_API_KEY through your secret manager.
$env:LLM_BASE_URL="https://generativelanguage.googleapis.com/v1beta/openai"
$env:LLM_MODEL="gemini-2.5-flash"
```
These are configurable for OpenAI-compatible Gemini/Groq/etc. Genie uses tool/function calling to extract missing food search terms, not to authorize orders. Deterministic rules own all commerce actions. If the provider times out or fails, Genie falls back to deterministic extraction. Live model usage needs a real provider key; the measured baseline below used no LLM and no paid calls. Do not commit credentials.

## Connect an MCP client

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

## Tests and evaluation

```bash
python -m unittest discover -s tests -v
python scripts/evaluate.py --min-success-rate 0.90 --max-violations 0
```

Run these commands from the project root. To evaluate a deployed instance, use `python scripts/evaluate.py --remote https://YOUR-HOST`. Each case starts with a fresh profile and goes through the chat API and MCP client. Cases that require checkout include a separate approval turn.


Latest local run (26 Dec 2026; Python 3.12; deterministic baseline):

| Metric | Measured |
| --- | ---: |
| Official intents exercised | 40 / 40 |
| Task success | 36 / 40 (90%) |
| Observed constraint violations | 0 |
| Average tool calls per case, including approval | 4.92 |
| Mean end-to-end latency, including approval | 170.64 ms |
| Model API cost | $0.00 (no paid model) |

### Where the four misses came from

The catalogue had no open restaurant matching the chicken biryani requests in Delhi and Pune (cases 15 and 29), or the dessert requests in Mumbai and Hyderabad (20 and 34). Genie used to stop there. It now looks for an alternative within the same constraints and asks before changing the order. Those four cases still count as misses because the requested dish was unavailable.

The [purchase trials](order_trials.json) show a similar case. With soy excluded, R003 had no eligible dish. The test checks that the menu is empty and explicitly approves switching to R021. Fourteen other trials stayed with the original restaurant.

## Deployment

Run the Dockerfile as a single web service. The included Render configuration uses temporary SQLite storage. For persistent accounts and orders, mount a writable disk at `/data` and set `TWIGGY_DB=/data/twiggy.sqlite`. Keep `TWIGGY_ENABLE_EVAL=true` for the test token endpoint.

Render’s hostname is detected automatically. On another host, add the public hostname to `TWIGGY_ALLOWED_HOSTS` alongside the defaults in [.env.example](.env.example). Configure `TWIGGY_ALLOWED_ORIGINS` for browser clients as needed.

Check `/healthz` for the catalogue counts, then run `python scripts/smoke_mcp.py --base https://YOUR-HOST`. The [deployment checklist](SUBMISSION.md) covers the clean-browser test and monitoring.

## Current limitations

The default parser handles common ordering phrases and some Hinglish. Voice input and playback depend on browser support and remain unverified. Delivery estimates use the city centre unless you supply coordinates. The app does not geocode street addresses.

## AI usage log

- **26 December 2026** — ChatGPT and Codex helped generate the FastAPI service, MCP tools, chat interface, tests and documentation. Follow-up work covered cart edits, group orders, allergy handling and deployment checks. The results above come from local runs.
- **27 December 2026** — Codex revised this README and refreshed the release checksums.
- **At runtime** — An optional model can extract search terms. The reported evaluation used the built-in parser with no model key.

The [paneer photograph](https://images.unsplash.com/photo-1567188040759-fb8a883dc6d8?w=700&q=85) is an illustrative image from Unsplash.
