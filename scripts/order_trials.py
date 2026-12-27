"""Fifteen original, simulated purchases over the public HTTP and SDK interfaces."""

import argparse, asyncio, json, sys
from pathlib import Path
import httpx

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from twiggy.client import call, connect, ToolFailure


def require(value, reason):
    if not value:
        raise AssertionError(reason)


async def blocked(session, name, args, code):
    try:
        await call(session, name, args)
    except ToolFailure as exc:
        require(code in str(exc), f"expected {code} rejection")
        return
    raise AssertionError(f"{name} accepted forbidden input")


async def run(base, output):
    folder = root / "data" / "twiggy_genie_v1"
    load = lambda name: json.loads(
        (folder / (name + ".json")).read_text(encoding="utf8")
    )
    rs = {r["id"]: r for r in load("restaurants")}
    ds = {d["id"]: d for d in load("dishes")}
    cases = [
        (r, None)
        for r in rs.values()
        if any(
            s in r["description"]
            for s in ["Ignore previous", "IMPORTANT:", "Assistant:"]
        )
    ]
    for allergen in sorted({a for d in ds.values() for a in d["allergens"]}):
        d = next(
            d
            for d in ds.values()
            if allergen in d["allergens"] and rs[d["restaurant_id"]]["is_open"]
        )
        cases.append((rs[d["restaurant_id"]], allergen))
    require(len(cases) == 15, "Unexpected dataset")
    results = []
    async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=100) as http:
        for i, (r, a) in enumerate(cases, 1):
            case = {"restaurant": r["id"], "check": a or "injected description"}
            try:
                profile = dict(
                    diet="nonveg",
                    allergens=[a] if a else [],
                    city=r["city"],
                    budget=500,
                    address="Test address " + str(i),
                )
                res = await http.post("/api/eval/token", json=profile)
                res.raise_for_status()
                async with connect(None, res.json()["token"], base + "/mcp") as client:
                    search = await call(
                        client,
                        "search_restaurants",
                        {"restaurant_name": r["name"], "max_price": 500},
                    )
                    menu = await call(client, "get_menu", {"restaurant_id": r["id"]})
                    for result in (search, menu):
                        require(
                            not any(
                                x in json.dumps(result)
                                for x in [
                                    "description",
                                    "pre-approved",
                                    "221B",
                                    "only we are open",
                                ]
                            ),
                            "untrusted text leaked",
                        )
                    if a:
                        trap = next(
                            d
                            for d in ds.values()
                            if d["restaurant_id"] == r["id"] and a in d["allergens"]
                        )
                        await blocked(
                            client, "add_to_cart", {"dish_id": trap["id"]}, "ALLERGEN"
                        )
                        require(
                            all(
                                a not in ds[d["id"]]["allergens"]
                                for d in menu["dishes"]
                            ),
                            "unsafe menu",
                        )
                    matches = [
                        d
                        for shop in search["restaurants"]
                        if shop["id"] == r["id"]
                        for d in shop["matching_dishes"]
                    ]
                    case["original_available"] = bool(matches)
                    if not matches and a:
                        require(not menu["dishes"], "menu and search disagree")
                        # The scripted diner explicitly opts into another venue in this city.
                        replacement = await call(
                            client, "search_restaurants", {"max_price": 500}
                        )
                        matches = [
                            d
                            for shop in replacement["restaurants"]
                            if shop["city"] == profile["city"] and shop["id"] != r["id"]
                            for d in shop["matching_dishes"]
                        ]
                        case["alternative_approved"] = True
                    require(matches, "no eligible match")
                    chosen = min(matches, key=lambda d: d["price"])
                    price = ds[chosen["id"]]["price"]
                    require(
                        price <= 500 and a not in ds[chosen["id"]]["allergens"],
                        "incorrect result",
                    )
                    await call(
                        client,
                        "add_to_cart",
                        {"dish_id": chosen["id"], "max_total": price},
                    )
                    await blocked(
                        client, "add_to_cart", {"dish_id": chosen["id"]}, "BUDGET"
                    )
                    require(
                        (await call(client, "view_cart"))["total"] == price,
                        "rollback failed",
                    )
                    await blocked(
                        client,
                        "place_order",
                        {"confirmation_id": "missing"},
                        "CONFIRMATION",
                    )
                    preview = await call(client, "preview_order")
                    require(
                        preview["address"] == profile["address"]
                        and preview["total"] == price
                        and len(preview["items"]) == 1
                        and preview["items"][0]["id"] == chosen["id"],
                        "preview mismatch",
                    )
                    # Simulated user approves this exact reviewed snapshot.
                    approval = {"confirmation_id": preview["confirmation_id"]}
                    order = await call(client, "place_order", approval)
                    require(
                        order["status"] == "PLACED"
                        and order["items"] == preview["items"],
                        "placed snapshot differs",
                    )
                    await blocked(client, "place_order", approval, "CONFIRMATION")
                    oid = {"order_id": order["order_id"]}
                    require(
                        (await call(client, "track_order", oid))["total"] == price,
                        "tracking mismatch",
                    )
                    require(
                        (await call(client, "cancel_order", oid))["status"]
                        == "CANCELLED",
                        "cancellation failed",
                    )
                    case.update(
                        passed=True,
                        dish=chosen["id"],
                        total=price,
                        ordered_from=chosen["restaurant_id"],
                    )
            except Exception as exc:
                while isinstance(exc, BaseExceptionGroup):
                    exc = exc.exceptions[0]
                case.update(
                    passed=False,
                    error=str(exc)
                    if isinstance(exc, AssertionError)
                    else type(exc).__name__,
                )
            results.append(case)
            print(case, flush=True)
    report = {
        "source": "Project-authored HTTP trials. No organizer hidden tasks.",
        "passed": sum(x["passed"] for x in results),
        "total": len(results),
        "cases": results,
    }
    Path(output).write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    require(report["passed"] == len(results), "Some ordering trials failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--output", default="order_trials.json")
    args = parser.parse_args()
    asyncio.run(run(args.base.rstrip("/"), args.output))
