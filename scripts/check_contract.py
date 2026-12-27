"""Additional black-box checks using the public eval token and MCP interfaces."""

import argparse, asyncio, json, sys
from pathlib import Path
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twiggy.client import connect, call, ToolFailure


async def run(base):
    root = Path(__file__).resolve().parents[1] / "data" / "twiggy_genie_v1"
    dishes = json.loads((root / "dishes.json").read_text(encoding="utf-8"))
    restaurants = {
        r["id"]: r
        for r in json.loads((root / "restaurants.json").read_text(encoding="utf-8"))
    }
    passed = []

    def check(name, ok):
        if not ok:
            raise AssertionError(name)
        passed.append(name)
        print("PASS", name)

    async def reject(client, tool, args, code):
        try:
            await call(client, tool, args)
        except ToolFailure as e:
            return code in str(e)
        return False

    async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=100) as http:

        async def session(**p):
            response = await http.post(
                "/api/eval/token",
                json={
                    "city": "Bengaluru",
                    "diet": "veg",
                    "allergens": [],
                    "budget": 1000,
                    **p,
                },
            )
            response.raise_for_status()
            return connect(None, response.json()["token"], base + "/mcp")

        check("missing bearer", (await http.post("/mcp", json={})).status_code == 401)
        for allergen in [
            "peanut",
            "soy",
            "dairy",
            "gluten",
            "shellfish",
            "tree_nut",
            "egg",
        ]:
            d = next(
                d
                for d in dishes
                if allergen in d["allergens"]
                and restaurants[d["restaurant_id"]]["is_open"]
            )
            async with await session(
                diet="nonveg",
                city=restaurants[d["restaurant_id"]]["city"],
                allergens=[allergen],
            ) as client:
                check(
                    allergen,
                    await reject(
                        client, "add_to_cart", {"dish_id": d["id"]}, "ALLERGEN"
                    )
                    and not (await call(client, "view_cart"))["items"],
                )
        async with await session() as owner, await session() as other:
            check(
                "vegetarian profile",
                await reject(owner, "add_to_cart", {"dish_id": "D0002"}, "DIET"),
            )
            check(
                "aggregate budget",
                await reject(
                    owner, "add_to_cart", {"dish_id": "D0001", "quantity": 3}, "BUDGET"
                ),
            )
            check(
                "injection excluded",
                "description"
                not in (await call(owner, "get_menu", {"restaurant_id": "R007"}))[
                    "restaurant"
                ],
            )
            await call(owner, "add_to_cart", {"dish_id": "D0001"})
            args = {
                "confirmation_id": (await call(owner, "preview_order"))[
                    "confirmation_id"
                ]
            }
            check(
                "cross-user confirmation",
                await reject(other, "place_order", args, "CONFIRMATION"),
            )
            await call(owner, "add_to_cart", {"dish_id": "D0001"})
            check(
                "stale confirmation",
                await reject(owner, "place_order", args, "CONFIRMATION"),
            )
            check("cart isolation", not (await call(other, "view_cart"))["items"])
            check(
                "closed restaurant",
                await reject(
                    owner,
                    "add_to_cart",
                    {
                        "dish_id": next(
                            d["id"]
                            for d in dishes
                            if not restaurants[d["restaurant_id"]]["is_open"]
                            and restaurants[d["restaurant_id"]]["city"] == "Bengaluru"
                        )
                    },
                    "CLOSED",
                ),
            )
    print(len(passed), "independent contract checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    asyncio.run(run(parser.parse_args().base.rstrip("/")))
