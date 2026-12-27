"""Real network smoke test for a running local or remote MCP endpoint."""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx

from twiggy.client import ToolFailure, call, connect


async def main(base):
    base = base.rstrip("/")
    async with httpx.AsyncClient(trust_env=False, timeout=100) as h:
        r = await h.post(
            base + "/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "budget": 500,
            },
        )
        r.raise_for_status()
        token = r.json()["token"]
    async with connect(None, token, base + "/mcp") as s:
        tools = (await s.list_tools()).tools
        assert len(tools) == 8 and all(t.outputSchema for t in tools)
        print("Discovered:", ", ".join(t.name for t in tools))
        matches = await call(
            s, "search_restaurants", {"max_price": 300, "max_eta": 30, "min_spice": 4}
        )
        d = matches["restaurants"][0]["matching_dishes"][0]
        await call(s, "get_menu", {"restaurant_id": d["restaurant_id"]})
        await call(s, "add_to_cart", {"dish_id": d["id"]})
        assert (await call(s, "view_cart"))["total"] <= 300
        try:
            await call(s, "place_order", {"confirmation_id": "invalid"})
        except ToolFailure:
            print("Invalid confirmation rejected")
        else:
            raise AssertionError("Invalid confirmation accepted")
        p = await call(s, "preview_order")
        print("Preview total:", p["total"], "— smoke test explicitly approves")
        order = await call(s, "place_order", {"confirmation_id": p["confirmation_id"]})
        assert (await call(s, "track_order", {"order_id": order["order_id"]}))[
            "status"
        ] == "PLACED"
        assert (await call(s, "cancel_order", {"order_id": order["order_id"]}))[
            "status"
        ] == "CANCELLED"
        print(
            "PASS: authenticated Streamable HTTP tool discovery, search, menu, cart, preview, place, track, cancel"
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://127.0.0.1:8000")
    asyncio.run(main(p.parse_args().base))
