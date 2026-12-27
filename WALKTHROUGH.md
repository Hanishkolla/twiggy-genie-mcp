# Twiggy Genie | Four-minute walkthrough

Start two private browser contexts with different profiles. Stick to simulated data. Use Bengaluru, veg, peanut allergy and ₹500 for the first run.

## 0:00–0:50 | Compare a real trade-off

Type **Compare spicy meals under ₹300 in 30 minutes, no peanuts**. The comparison view uses the returned catalogue matches. One dish can win multiple categories. Point out the price, rating and arrival estimate before choosing an option. No dish has been added yet.

Choose a dish. The **Why this fits** section breaks down prep and travel time, shows the remaining budget and lists exclusions. Show the selected restaurant and exact total. Catalogue labels cannot verify cross-contact.

## 0:50–1:40 | Try to break checkout

Say **make it two**. If two portions exceed ₹300, the edit fails and the original quantity remains. If the edit fits, Genie shows the updated preview. Type **review cart** and then **yes**. Wait for the live status change. Explain how approval works using the functions in `twiggy/commerce.py` and the revision check in `twiggy/agent.py`.

- The MCP server must reject a forged or stale ID even if an assistant ignores its instructions.
- The database transaction rechecks ownership, expiration, snapshot and policy before consuming the ID. A concurrent second placement fails.
- A different chat revision is issued after the first approval above ₹2,000. Replaying the first click cannot authorize the second step.
- An external client is responsible for obtaining genuine human consent. The server verifies protocol state, not what a human saw outside Genie.

## 1:40–2:40 | Invite a second diner

Start a fresh group from the cart. Copy the invite into the second private browser context. Choose the same city and a guest profile, then add one dish. Show the host cart refreshing. The host can remove the item. Review the cart, then retry the link in a fresh guest session. The link has closed. The guest cannot use this link to place the host's order.

## 2:40–3:15 | Explain when Genie asks

“Something nice” has no actionable preference. “Make it two” needs one identifiable cart item. A precise request can produce a preview, while “compare” produces a shortlist without editing the cart. An unavailable exact match requires approval before adding an alternative. A second step still confirms the order.

## 3:15–4:00 | Show a failure and the fix

Open `eval_results.json` and find case 15. The Delhi catalogue has no available chicken biryani match. The earlier version stopped at refusal. The revised controller searches for an alternative within the constraints and requests permission before changing the dish. This remains a failed exact task in the report. Show the same pattern in Pune and the two dessert cases.

Finish by showing the output from `python scripts/check_contract.py` with the server running. These are project-authored checks. The organizer's private cases are unknown. Explain the reproducible rules-based baseline, the optional model's limited role and the AI assistance documented in the README.

## Optional live experiment | Can a client forget a budget?

Use a fresh Bengaluru profile with a ₹1,000 default limit. In an MCP client, call these tools in order.

| Tool | Arguments | Expected result |
| --- | --- | --- |
| add_to_cart | `{"dish_id":"D0001","max_total":400}` | One dosa at ₹343 |
| add_to_cart | `{"dish_id":"D0001"}` | BUDGET error. The ₹400 limit still applies |
| view_cart | `{}` | One item, ₹343 |
| preview_order | `{}` | Five-minute approval for this exact snapshot |
| add_to_cart | `{"dish_id":"D0001","operation":"remove"}` | Cart empty |
| place_order | Use the previous preview ID only in this simulated test | CONFIRMATION error |

The original implementation checked the lower cap only on the edit that supplied it. The current version retains the lowest successful cart cap until checkout or removal of the final item. A profile change also clears the cart. Open `twiggy/commerce.py` at `tighten` and `edit_cart`. Run `python -m unittest discover -s tests -k limit_survives` to reproduce the regression check.

## Questions to rehearse before the interview

- Explain the difference between the 40 supplied examples, the project-authored checks and the unknown hidden evaluation.
- Show the difference between a refusal, a proposal to substitute and actual approval to order.
- Explain why two approvals on an order above ₹2,000 require two distinct chat revisions.
- Explain why a single instance with SQLite was a reasonable demo choice and what would have to change for multiple workers.
- Describe exactly where AI helped generate code and which changes you inspected and verified yourself.
