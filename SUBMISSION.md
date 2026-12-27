# Submission gate — Twiggy Genie

**Do not submit the ZIP alone.** The brief requires a new public GitHub repository and live HTTPS MCP endpoint. A locally working app is only one part of the evaluation.

## Evidence by scoring area

| Rubric | Evidence to show | Remaining limitation |
| --- | --- | --- |
| Auth and data model (10) | Fresh profiles, signup/login, hashed bearer tokens, row-scoped orders/cart, lockout tests | Demo auth is not production identity verification |
| Commerce (15) | 120 restaurants / 3,000 original dishes; filter, ETA, closed venue, lifecycle tests | Optional browser coordinates; city-centre default when coordinates unavailable; simulated status |
| MCP (20) | Exact eight tool names, official SDK Streamable HTTP and typed input/output, real loopback SDK client | Public SDK verification and external client connection pending |
| Agent (20) | Multi-turn quantity, swaps, ambiguity, option choice, confirmation, local SSE, stale-tab rejection | Deterministic parser is bounded; optional paid LLM unverified |
| Guardrails (15) | Typed filters, transactional cart policies, one-use confirmation, separate high-value challenge, catalogue allowlist | Dataset-based, no guarantee against kitchen cross-contact; hidden tasks not known |
| Evals (10) | 40 supplied intents and per-case results, SDK contract and purchase trials | Four exact requests lacked available matches; 90% measured sample success is not an organizer score |
| Engineering (10) | README, architecture, release hashes, tests, CI, deployment blueprint, live gate | Repository and deployment not yet published |
| Bonus (up to 30) | Shared cart, option comparison and constraint explanation, safe alternate offers, IST meal suggestions, push tracking | Browser speech is implemented but unverified; weather omitted |

No prediction or guarantee of organizer marks or hiring outcome. The evaluation's hidden tests and walkthrough are independent of these checks.

## Publish, verify, submit (Windows)

1. Extract the ZIP into a fresh folder. Install Python 3.12, Git and GitHub CLI.
2. Start locally with `run_windows.bat`. Review the demo once.
3. In PowerShell, run `powershell -NoProfile -ExecutionPolicy Bypass -File .\Publish-Twiggy.ps1`. Use your GitHub account in the browser authorization prompt. The script stages only release files and creates a new public repository with a fresh history. Compare its creation time with the official brief unlock.
4. Open the printed Render Blueprint link and deploy. Choose a service plan and persistent disk appropriate for continuous availability through **2 February 2027 IST**; a free service may sleep and temporary SQLite data can disappear. Set the database path to the mounted disk. Do not commit provider keys. No LLM key is needed for baseline functionality.
5. Run `.\Verify-Twiggy.ps1 -Url https://YOUR-HOST`. This also configures the scheduled health check in GitHub Actions.
6. In the existing Python environment install Playwright and Chromium: `python -m pip install playwright`, then `python -m playwright install chromium`.
7. Run the final public gate, replacing the placeholders with the real values:

   ```powershell
   python scripts/submission_gate.py --repo OWNER/REPO --url https://YOUR-HOST --unlocked-at "ACTUAL-ISO-TIMESTAMP-WITH-TIMEZONE"
   ```

   The tool checks local manifest, anonymous GitHub access, creation timestamp, required files and source hashes, HTTPS homepage, catalogue counts, bearer challenge, live SDK, guardrails and clean-browser order flow. It writes a report. It fails closed if a public link is missing. Manually verify full-history secret hygiene, uptime plan and actual portal requirements. An automated PASS is not an official evaluation result.
8. Submit the exact repository link and HTTPS `/mcp` link along with the Genie homepage if the portal accepts it. Do not submit a local URL. Keep the account and service active until reviews end.

## Walkthrough priorities (50% of final Round 2 score)

Demonstrate one safe order, a failed allergen mutation, and a rejected reused confirmation. Explain the database transaction in your own words. See [WALKTHROUGH.md](WALKTHROUGH.md) for the four-minute flow and deeper questions. Be able to reproduce an eval failure; do not memorize or claim that all intents passed. Disclose AI assistance as documented in README.

## Final manual checklist

- [ ] Public GitHub repo created after official unlock; clean history.
- [ ] HTTPS homepage works in a private window without sign-in to the hosting account.
- [ ] External MCP client lists all eight schemas with a fresh test token.
- [ ] Live gate passes and monitoring is enabled.
- [ ] Service remains active through 2 February 2027.
- [ ] Read README / ARCHITECTURE / WALKTHROUGH and rehearse using the live environment.
- [ ] Submit actual portal links, not the sample placeholders.
