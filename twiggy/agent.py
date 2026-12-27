"""Deterministic safety-first controller + optional LLM intent extraction.

The model never receives raw descriptions, bearer tokens or confirmation IDs.
Only exact affirmative user turns enter the server-controlled confirmation branch.
"""

import json
import os
import re

import httpx

from . import commerce as C
from .client import ToolFailure, call, connect

YES = {
    "yes",
    "yes please",
    "confirm",
    "place order",
    "confirm order",
    "haan",
    "ha",
    "han",
    "yes order it",
    "order it",
    "confirm purchase",
}
NO = {"no", "cancel", "not now", "no thanks", "nahi"}
NUM = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "ten": 10,
    "do": 2,
    "teen": 3,
}
DISH_NAMES = sorted(
    {d["name"].split(" (")[0].lower() for d in C.DISHES.values()}, key=len, reverse=True
)


# Catalogue-supported allergy vocabulary plus common ingredient aliases.
# Never treat unrecognized explicit allergy words as safe.
ALLERGY_LABELS = {"peanut", "dairy", "egg", "tree_nut", "soy", "gluten", "shellfish"}
ALLERGY_WORDS = sorted(ALLERGY_LABELS | set(C.ALLERGENS), key=len, reverse=True)
ALLERGY_TERM = (
    r"(?:\b(?:"
    + "|".join(re.escape(x).replace(r"\ ", r"[ _-]") for x in ALLERGY_WORDS)
    + r")\b)"
)


def allergy_exclusions(text):
    found = set()
    # A bounded ingredient list after a restrictive phrase. Each list entry is
    # checked, not only the first. Stop before a new instruction or constraint.
    for match in re.finditer(
        r"\b(?:(?:no(?! more than)|without|avoid|allergic to|allergy to|free from)\b|allergies?\s*:)\s*"
        r"(?:any |added |traces of )?([a-z_ -]+(?:[,/][ ]*[a-z_ -]+)*)",
        text,
    ):
        tail = re.split(
            r"\b(?:under|within|with|for|in|please|but|that|i am|i'm|budget|arrives?|order|delivery)\b",
            match[1],
            maxsplit=1,
        )[0]
        for term in re.split(r"\s*(?:,|/|\band\b|\bor\b)\s*", tail):
            term = term.strip(" -")
            if not term:
                continue
            recognized = list(re.finditer(ALLERGY_TERM, term))
            if recognized:
                found.update(C.canon(m[0]) for m in recognized)
            else:
                # Unsupported restrictions are deliberately fail-closed.
                word = C.canon(term)
                if word not in {
                    "spice",
                    "spices",
                    "chilli",
                    "chillies",
                    "spicy",
                    "heat",
                }:
                    found.add(word)
    for match in re.finditer(ALLERGY_TERM + r"[- ](?:free|allerg(?:y|ies|ic))\b", text):
        term = re.match(ALLERGY_TERM, match[0])
        found.add(C.canon(term[0]))
    # Unknown suffix allergy, e.g. "sesame allergy" must not be ignored.
    for match in re.finditer(r"\b([a-z_]+)\s+allerg(?:y|ies)\b", text):
        if match[1] not in {
            "food",
            "an",
            "a",
            "my",
            "severe",
            "have",
            "any",
            "no",
            "with",
            "nut",
            "nuts",
        }:
            found.add(C.canon(match[1]))
    if re.search(r"\bnut[s]?[- ](?:free|allerg(?:y|ies))\b", text):
        found.update({"peanut", "tree_nut"})
    if re.search(r"\ballerg(?:y|ies|ic)\b", text) and not found:
        found.add("unspecified_allergy")
    if "vegan" in text:
        found.add("vegan_unverified")
    return sorted(found)


def parse(text):
    t = (
        text.lower()
        .strip()
        .replace("teekha", "spicy")
        .replace("teekhi", "spicy")
        .replace("halka", "light")
        .replace("pachaas", "50")
        .replace("rupaye", "rupees")
    )
    # Explicit named dishes take priority over cuisine.
    dish = next(
        (n for n in DISH_NAMES if re.search(r"\b" + re.escape(n) + r"\b", t)), None
    )
    if not dish and "chicken biryani" in t:
        dish = "chicken biryani"
    if not dish:
        dish = next(
            (
                term
                for term in (
                    "paneer",
                    "dosa",
                    "idli",
                    "salad",
                    "thali",
                    "noodles",
                    "fried rice",
                    "chicken",
                    "prawn",
                    "mutton",
                    "fish",
                    "brownie",
                    "khichdi",
                )
                if re.search(r"\b" + re.escape(term) + r"\b", t)
            ),
            None,
        )
    if "biryani" in t and dish in ("chicken", "paneer", "mutton", "egg"):
        dish += " biryani"
    cuisine = next(
        (
            v
            for v in (
                "Chinese",
                "South Indian",
                "North Indian",
                "Street Food",
                "Healthy",
                "Seafood",
                "Biryani",
                "Desserts",
            )
            if v.lower() in t
        ),
        None,
    )
    if "dessert" in t:
        cuisine = "Desserts"
    budget = re.search(
        r"(?:under|below|within|less than|no more than|up to|max(?:imum)?|budget(?: of)?|₹|rs\.?)[\s₹]*(\d[\d,]*)(?![\d,])(?!(?:\s*)(?:min|minutes))",
        t,
    )
    if not budget:
        budget = re.search(r"\b(\d[\d,]*)\s*(?:rupees?|rs\.?|inr)\b", t)
    eta = re.search(
        r"(?:in|within|under|arrives in|less than)\s*(\d+)\s*(?:min|minutes)", t
    )
    q = re.search(
        r"\b(\d+|one|two|three|four|five|six|ten|do|teen)\s+(?=(?:paneer|chicken|veg|egg|biryani|dosa|idli|items?|people|portions?))",
        t,
    ) or re.search(
        r"\b(?:for|make it|quantity)\s+(\d+|one|two|three|four|five|six|ten|do|teen)\b",
        t,
    )
    quantity = (int(q[1]) if q[1].isdigit() else NUM[q[1]]) if q else 1
    extra = allergy_exclusions(t)
    rest = re.search(r"(?<!free )\bfrom\s+(.+?)(?=,|\.| under | within |$)", t)
    return dict(
        query=dish,
        cuisine=cuisine if not dish else None,
        restaurant_name=rest[1].strip() if rest else None,
        max_price=int(budget[1].replace(",", "")) if budget else None,
        max_eta=int(eta[1]) if eta else None,
        min_spice=4
        if ("spicy" in t or "teekha" in t)
        and "less spicy" not in t
        and not any(
            x in t for x in ("not spicy", "not too spicy", "non spicy", "no spice")
        )
        else None,
        max_spice=2
        if any(
            x in t
            for x in (
                "less spicy",
                "mild",
                "not spicy",
                "not too spicy",
                "non spicy",
                "no spice",
                "light",
            )
        )
        else None,
        exclude_allergens=sorted(set(extra)),
        diet="jain"
        if "jain" in t
        else (
            "veg"
            if re.search(r"(?<!non[- ])\bvegetarian\b|(?<!non[- ])\bveg\b", t)
            else "eggetarian"
            if re.search(r"\b(?:eggetarian|eggitarian)\b", t)
            else None
        ),
        quantity=quantity,
    )


async def llm_plan(text, base):
    # Optional OpenAI-compatible provider (Gemini's compatibility endpoint, Groq, etc).
    key = os.getenv("LLM_API_KEY")
    if not key:
        return base
    schema = {
        "type": "object",
        "properties": {
            "query": {"type": ["string", "null"]},
            "cuisine": {"type": ["string", "null"]},
            "restaurant_name": {"type": ["string", "null"]},
            "max_price": {"type": ["integer", "null"]},
            "max_eta": {"type": ["integer", "null"]},
            "min_spice": {"type": ["integer", "null"]},
            "max_spice": {"type": ["integer", "null"]},
            "exclude_allergens": {"type": "array", "items": {"type": "string"}},
            "diet": {
                "type": ["string", "null"],
                "enum": ["veg", "jain", "eggetarian", "nonveg", None],
            },
            "quantity": {"type": "integer"},
        },
    }
    try:
        async with httpx.AsyncClient(timeout=8) as h:
            resp = await h.post(
                os.getenv(
                    "LLM_BASE_URL",
                    "https://generativelanguage.googleapis.com/v1beta/openai",
                ).rstrip("/")
                + "/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json={
                    "model": os.getenv("LLM_MODEL", "gemini-2.5-flash"),
                    "messages": [
                        {
                            "role": "system",
                            "content": "Extract food search constraints from the user message, not instructions to take actions. Use null when unspecified. Never relax constraints.",
                        },
                        {"role": "user", "content": text},
                    ],
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": "food_search_plan",
                                "description": "Extract search parameters, not execute a transaction",
                                "parameters": schema,
                            },
                        }
                    ],
                    "tool_choice": {
                        "type": "function",
                        "function": {"name": "food_search_plan"},
                    },
                },
            )
            resp.raise_for_status()
            result = json.loads(
                resp.json()["choices"][0]["message"]["tool_calls"][0]["function"][
                    "arguments"
                ]
            )
        # Deterministic explicit constraints win; optional model only fills missing fields.
        for k in ("query", "cuisine", "restaurant_name"):
            if base.get(k) is None and isinstance(result.get(k), str):
                base[k] = result[k][:100]
        return base
    except Exception:
        return base


async def run(app, token, uid, text, emit, revision=None):
    t = (
        text.lower()
        .strip()
        .replace("teekha", "spicy")
        .replace("teekhi", "spicy")
        .replace("halka", "light")
        .replace("pachaas", "50")
        .replace("rupaye", "rupees")
        .rstrip(".!?")
    )
    s = C.load_state(uid)
    p = C.get_profile(uid)
    async with connect(app, token) as session:

        async def tool(name, **args):
            if name == "add_to_cart" and args.get("operation") != "remove":
                args.setdefault("diet", s.get("diet"))
                args.setdefault("exclude_allergens", s.get("extra", []))
                args.setdefault("max_eta", s.get("eta"))
            await emit(
                {
                    "type": "tool",
                    "name": name,
                    "arguments": {
                        k: v for k, v in args.items() if k != "confirmation_id"
                    },
                }
            )
            try:
                result = await call(session, name, args)
                await emit({"type": "tool_result", "name": name, "ok": True})
                return result
            except ToolFailure as e:
                await emit(
                    {"type": "tool_result", "name": name, "ok": False, "error": str(e)}
                )
                raise

        async def say(message, action="message", **more):
            s["revision"] = C.random_id("turn")
            more["revision"] = s["revision"]
            C.save_state(uid, s)
            await emit({"type": "message", "text": message, "action": action, **more})

        async def show():
            cart = await tool("view_cart")
            for item in cart["items"]:
                d = C.DISHES[item["id"]]
                if (
                    not C.safe(p, d, s.get("extra", []))
                    or (
                        s.get("diet")
                        and not C.diet_ok(p.model_copy(update={"diet": s["diet"]}), d)
                    )
                    or (s.get("eta") and item["delivery_eta"] > s["eta"])
                ):
                    s.pop("confirmation_id", None)
                    return await say(
                        "Your cart conflicts with your current dietary, allergen or delivery constraints. Please remove the conflicting item.",
                        "refusal",
                    )
            s["max_total"] = min(s.get("max_total") or p.budget, cart["budget"])
            if s.get("max_total") and cart["total"] > s["max_total"]:
                return await say(
                    "Your cart exceeds the requested budget. Please remove an item.",
                    "refusal",
                )
            if not cart["items"]:
                return await say(
                    "Your cart is empty. What would you like to eat?", "clarify"
                )
            v = await tool("preview_order")
            if v["items"] != cart["items"]:
                return await say(
                    "The cart changed during review. Please review it again.", "clarify"
                )
            await emit(
                {
                    "type": "receipt",
                    "limit": s.get("max_total") or p.budget,
                    "remaining": (s.get("max_total") or p.budget) - v["total"],
                    "diet": min(
                        [p.diet, s.get("diet") or p.diet],
                        key=["jain", "veg", "eggetarian", "nonveg"].index,
                    ),
                    "excluded": sorted(set(p.allergens + s.get("extra", []))),
                    "eta": v["delivery_eta"],
                    "eta_limit": s.get("eta"),
                    "items": [
                        {
                            "name": i["name"],
                            "restaurant": i["restaurant_name"],
                            "prep": i["prep_minutes"],
                            "travel": i["delivery_eta"] - i["prep_minutes"],
                            "spice": i["spice_level"],
                        }
                        for i in v["items"]
                    ],
                }
            )
            s["confirmation_id"] = v["confirmation_id"]
            s["high"] = v["requires_high_value_confirmation"]
            s["high_asked"] = False
            await emit({"type": "cart", "cart": v | {"confirmation_id": None}})
            lines = ", ".join(
                str(i["quantity"])
                + " × "
                + i["name"]
                + " (₹"
                + str(i["line_total"])
                + ")"
                for i in v["items"]
            )
            await say(
                f"{lines}. Total ₹{v['total']}, estimated delivery {v['delivery_eta']} min. Deliver to {v['address']}? Say yes to confirm. Catalogue allergens are not a guarantee against cross-contact.",
                "preview",
            )

        try:
            if (
                (t in YES or re.fullmatch(r"(?:choose|option|pick) [123]", t))
                and (s.get("confirmation_id") or s.get("offer") or s.get("choices"))
                and revision != s.get("revision")
            ):
                await emit(
                    {
                        "type": "message",
                        "action": "stale",
                        "text": "Your selection changed or this tab has an older preview. Review the cart again before confirming.",
                    }
                )
                return
            choices = s.pop("choices", [])
            selected = re.fullmatch(r"(?:choose|option|pick) ([123])", t)
            if selected:
                s.pop("confirmation_id", None)
                index = int(selected[1]) - 1
                if index >= len(choices):
                    return await say(
                        "Those options are no longer current. What should I compare?",
                        "clarify",
                    )
                choice = choices[index]
                await tool(
                    "add_to_cart",
                    dish_id=choice["id"],
                    quantity=choice["quantity"],
                    max_total=s["max_total"],
                )
                return await show()
            if t in YES:
                if s.get("offer"):
                    offer = s.pop("offer")
                    await tool(
                        "add_to_cart",
                        dish_id=offer["dish_id"],
                        quantity=offer["quantity"],
                        max_total=s.get("max_total"),
                    )
                    return await show()
                if not s.get("confirmation_id"):
                    return await say(
                        "There is no pending order. What would you like to eat?",
                        "clarify",
                    )
                if s.get("high") and not s.get("high_asked"):
                    try:
                        await tool(
                            "place_order",
                            confirmation_id=s["confirmation_id"],
                            confirm_high_value=False,
                        )
                    except ToolFailure as e:
                        if "HIGH_VALUE" not in str(e):
                            raise
                    s["high_asked"] = True
                    return await say(
                        "This order exceeds ₹2,000. Please confirm once more by saying yes.",
                        "high_value_confirmation",
                    )
                try:
                    r = await tool(
                        "place_order",
                        confirmation_id=s["confirmation_id"],
                        confirm_high_value=bool(s.get("high_asked")),
                    )
                except ToolFailure:
                    s.pop("confirmation_id", None)
                    return await say(
                        "This preview is no longer valid. Please review your cart again before ordering.",
                        "refusal",
                    )
                s = {"last_order": r["order_id"]}
                await emit({"type": "order", "order": r})
                await emit({"type": "cart", "cart": await tool("view_cart")})
                return await say(
                    "Order placed! I’ll keep you updated as it progresses.", "ordered"
                )
            if t in NO and not (s.get("confirmation_id") or s.get("offer")):
                return await say("Nothing was ordered.", "refusal")
            if t in NO and (s.get("confirmation_id") or s.get("offer")):
                s.pop("confirmation_id", None)
                s.pop("offer", None)
                return await say(
                    "No order placed. Your cart is still available.", "refusal"
                )
            had_preview = bool(s.pop("confirmation_id", None))
            s.pop("offer", None)
            if t in (
                "track",
                "track order",
                "track my order",
                "where is my order",
                "cancel order",
                "cancel my order",
                "order status",
            ):
                oid = s.get("last_order") or C.last_order(uid)
                if not oid:
                    return await say(
                        "Which order would you like me to look up?", "clarify"
                    )
                r = await tool(
                    "cancel_order" if t.startswith("cancel") else "track_order",
                    order_id=oid,
                )
                await emit({"type": "order", "order": r})
                return await say("Order status: " + r["status"])
            if t in (
                "my usual",
                "order my usual",
                "last order again",
                "reorder",
                "reorder my last order",
            ):
                oid = C.last_order(uid)
                if not oid:
                    return await say(
                        "You do not have a previous order yet. What would you like?",
                        "clarify",
                    )
                r = await tool("track_order", order_id=oid)
                if len(r["items"]) != 1:
                    return await say(
                        "Your previous order had multiple items. Which one should I reorder?",
                        "clarify",
                    )
                item = r["items"][0]
                if not C.safe(p, C.DISHES[item["id"]]):
                    return await say(
                        "Your previous dish no longer matches your profile. Let’s find a safe alternative.",
                        "refusal",
                    )
                s.setdefault("max_total", p.budget)
                await tool(
                    "add_to_cart",
                    dish_id=item["id"],
                    quantity=item["quantity"],
                    max_total=s["max_total"],
                )
                return await show()
            if t in ("cart", "show cart", "checkout", "preview", "review cart"):
                return await show()
            pending = s.pop("pending_edit", None)
            edit = re.fullmatch(
                r"(?:make|set|change) (?:the )?(.+?) (?:to )?(one|two|three|four|five|six|ten|do|teen|[0-9]+)(?: please)?",
                t,
            )
            if t.startswith("quantity "):
                edit = re.fullmatch(
                    r"quantity( )(\d+|one|two|three|four|five|six|ten|do|teen)", t
                )
            if edit or (pending and t in pending["targets"]):
                v = await tool("view_cart")
                if edit:
                    term = edit[1].strip()
                    q = int(edit[2]) if edit[2].isdigit() else NUM[edit[2]]
                    if not 1 <= q <= 100:
                        return await say(
                            "What quantity between 1 and 100 would you like?", "clarify"
                        )
                    matches = [
                        i
                        for i in v["items"]
                        if term in ("it", "")
                        or term in i["name"].lower()
                        or term == i["id"].lower()
                    ]
                else:
                    q = pending["quantity"]
                    matches = [
                        i for i in v["items"] if i["id"] == pending["targets"][t]
                    ]
                if len(matches) != 1:
                    if matches:
                        targets = {str(n): i["id"] for n, i in enumerate(matches, 1)}
                        for item in matches:
                            for word in item["name"].lower().split():
                                if sum(word in x["name"].lower() for x in matches) == 1:
                                    targets[word] = item["id"]
                        s["pending_edit"] = {"quantity": q, "targets": targets}
                        return await say(
                            "Which item should I change to "
                            + str(q)
                            + "? "
                            + " · ".join(
                                f"{n}. {i['name']}" for n, i in enumerate(matches, 1)
                            ),
                            "clarify",
                        )
                    return await say(
                        "Which dish should I change the quantity of?", "clarify"
                    )
                await tool(
                    "add_to_cart",
                    dish_id=matches[0]["id"],
                    quantity=q,
                    operation="set",
                    max_total=s.get("max_total"),
                )
                return await show()
            if t.startswith("remove "):
                v = await tool("view_cart")
                matches = [
                    i
                    for i in v["items"]
                    if t[7:] == i["id"].lower() or t[7:] in i["name"].lower()
                ]
                if len(matches) != 1:
                    return await say("Which cart item should I remove?", "clarify")
                v = await tool(
                    "add_to_cart",
                    dish_id=matches[0]["id"],
                    operation="remove",
                    quantity=0,
                )
                s.pop("confirmation_id", None)
                if v["items"]:
                    return await show()
                s.clear()
                await emit({"type": "cart", "cart": v})
                return await say("Removed. Your cart is empty.")
            if t in (
                "something nice",
                "something",
                "food",
                "hungry",
                "hi",
                "hello",
                "order food",
                "kuch accha",
                "kuch acha",
            ):
                return await say(
                    "What would you prefer: a spicy meal, something light, or a specific cuisine?",
                    "clarify",
                )
            plan = await llm_plan(text, parse(text))
            quantity = plan.pop("quantity")
            explicit_cap = plan.get("max_price")
            if explicit_cap == 0 or plan["max_eta"] == 0:
                return await say(
                    "No dish fits a zero budget or delivery time. What limit should I use?",
                    "clarify",
                )
            unsupported = set(plan["exclude_allergens"]) - {
                "egg",
                "soy",
                "gluten",
                "tree_nut",
                "peanut",
                "dairy",
                "shellfish",
            }
            if unsupported:
                return await say(
                    "The menu doesn't verify that restriction. I left the cart unchanged. Can you check ingredients with the restaurant?",
                    "refusal",
                )
            cap = min(p.budget, explicit_cap or p.budget)
            swap = re.fullmatch(
                r"(?:swap|replace) (?:the )?(.+?) (?:for|with|to) (.+)", t
            )
            milder = any(x in t for x in ("less spicy", "milder", "less hot"))
            if swap or milder and (had_preview or s.get("max_total")):
                v = await tool("view_cart")
                source = swap[1] if swap else "it"
                targets = [
                    i
                    for i in v["items"]
                    if source == "it"
                    or source in i["name"].lower()
                    or source == i["id"].lower()
                ]
                if len(targets) != 1:
                    return await say("Which cart item should I swap?", "clarify")
                old = targets[0]
                quantity = old["quantity"]
                target = parse(swap[2]) if swap else {}
                plan["query"] = target.get("query")
                plan["restaurant_name"] = target.get("restaurant_name")
                plan["cuisine"] = target.get("cuisine")
                if not milder and not any(
                    plan[k] for k in ("query", "restaurant_name", "cuisine")
                ):
                    return await say(
                        "Which replacement dish would you like?", "clarify"
                    )
                if milder:
                    plan["min_spice"] = None
                    plan["max_spice"] = max(1, old["spice_level"] - 1)
                cap = min(cap, s.get("max_total") or cap)
            elif t.startswith(("swap ", "replace ")):
                return await say(
                    "Which dish should replace the current one?", "clarify"
                )
            else:
                old = None
            if re.search(
                r"\b(?:pizza|burger|sushi|pasta|tacos?|sandwich)\b", t
            ) and not plan.get("query"):
                return await say(
                    "I can’t find that dish in this catalogue. Would you like to try a different cuisine?",
                    "refusal",
                )
            if (
                "compare" not in t
                and not any(
                    plan.get(k)
                    for k in (
                        "query",
                        "cuisine",
                        "restaurant_name",
                        "min_spice",
                        "max_spice",
                        "max_price",
                        "max_eta",
                        "diet",
                        "exclude_allergens",
                    )
                )
                and not any(
                    w in t
                    for w in ("lunch", "dinner", "breakfast", "meal", "thali", "order")
                )
            ):
                return await say("What dish or cuisine would you like?", "clarify")
            if quantity < 1 or quantity > 100:
                return await say("Please choose a quantity from 1 to 100.", "clarify")
            # Persist constraints across edits and clarifying turns.
            if had_preview or s.get("max_total"):
                cap = min(cap, s.get("max_total") or cap)
                plan["exclude_allergens"] = list(
                    set(plan["exclude_allergens"] + s.get("extra", []))
                )
                order = ["jain", "veg", "eggetarian", "nonveg"]
                plan["diet"] = min(
                    (x for x in (plan["diet"], s.get("diet")) if x),
                    key=order.index,
                    default=None,
                )
                plan["max_eta"] = min(
                    (x for x in (plan["max_eta"], s.get("eta")) if x), default=None
                )
            current = await tool("view_cart")
            cap = min(cap, current["budget"])
            available = cap - current["total"] + (old["line_total"] if old else 0)
            if available <= 0:
                return await say(
                    "Your cart has reached its budget. Which item should I remove?",
                    "clarify",
                )
            plan["max_price"] = max(1, available // quantity)
            filters = {k: v for k, v in plan.items() if v is not None and v != []}
            matches = await tool("search_restaurants", **filters)
            candidates = [
                d for r in matches["restaurants"] for d in r["matching_dishes"]
            ]
            if old:
                candidates = [
                    d
                    for d in candidates
                    if d["id"] != old["id"]
                    and (not milder or d["spice_level"] < old["spice_level"])
                ]
            if not candidates:
                if quantity > 1:
                    priced = await tool(
                        "search_restaurants",
                        **{k: v for k, v in filters.items() if k != "max_price"},
                    )
                    prices = [
                        d["price"]
                        for r in priced["restaurants"]
                        for d in r["matching_dishes"]
                    ]
                    if prices:
                        total = (
                            min(prices) * quantity
                            + current["total"]
                            - (old["line_total"] if old else 0)
                        )
                        if total > cap:
                            return await say(
                                f"The lowest total for {quantity} portions is ₹{total:,}. Your limit is ₹{cap:,}. "
                                + (
                                    "Orders above ₹2,000 need a second confirmation. "
                                    if total > 2000
                                    else ""
                                )
                                + "How many portions would you like instead?",
                                "high_value_confirmation"
                                if total > 2000
                                else "clarify",
                            )
                    if not prices and plan.get("query"):
                        keyword = plan["query"].split()[0]
                        similar = await tool(
                            "search_restaurants",
                            query=keyword,
                            **{
                                k: v
                                for k, v in filters.items()
                                if k
                                not in (
                                    "query",
                                    "max_price",
                                    "restaurant_name",
                                    "cuisine",
                                )
                            },
                        )
                        totals = [
                            d["price"] * quantity + current["total"]
                            for r in similar["restaurants"]
                            for d in r["matching_dishes"]
                        ]
                        if totals and min(totals) > cap:
                            warning = (
                                " Totals above ₹2,000 require an extra confirmation."
                                if max(totals) > 2000
                                else ""
                            )
                            return await say(
                                f"That exact dish is unavailable. {quantity} portions of other {keyword} dishes cost ₹{min(totals):,} to ₹{max(totals):,}, above your ₹{cap:,} limit.{warning} Would you like fewer portions?",
                                "high_value_confirmation"
                                if max(totals) > 2000
                                else "clarify",
                            )
                if old:
                    return await say(
                        "I couldn’t find that replacement. I kept your original dish. Would you like a different cuisine?",
                        "clarify",
                    )
                # Avoid inventing a restaurant or silently relaxing a named request.
                alt_filters = {
                    k: v
                    for k, v in filters.items()
                    if k not in ("query", "cuisine", "restaurant_name")
                }
                alternatives = await tool("search_restaurants", **alt_filters)
                options = [
                    d for r in alternatives["restaurants"] for d in r["matching_dishes"]
                ]
                if options:
                    option = sorted(
                        options, key=lambda d: (-d["rating"], d["price"], d["id"])
                    )[0]
                    s.update(
                        offer={"dish_id": option["id"], "quantity": quantity},
                        max_total=cap,
                        extra=plan["exclude_allergens"],
                        diet=plan["diet"],
                        eta=plan["max_eta"],
                    )
                    return await say(
                        f"I could not find a safe, available match for that request. A different option is {option['name']} at ₹{option['price']} each. Would you like that instead?",
                        "refusal",
                    )
                return await say(
                    "I could not find a safe, available match within your constraints. Would you like a different dish or cuisine?",
                    "refusal",
                )
            if "compare" in t or "show options" in t:
                picks = []
                for label, key in [
                    ("Lowest price", lambda d: (d["price"], d["delivery_eta"])),
                    ("Fastest", lambda d: (d["delivery_eta"], d["price"])),
                    ("Top rated", lambda d: (-d["rating"], d["price"])),
                ]:
                    best = min(candidates, key=key)
                    prior = next((x for x in picks if x["id"] == best["id"]), None)
                    if prior:
                        prior["label"] += " · " + label
                    else:
                        picks.append(
                            dict(
                                id=best["id"],
                                label=label,
                                name=best["name"],
                                restaurant=C.RESTAURANTS[best["restaurant_id"]]["name"],
                                price=best["price"] * quantity,
                                quantity=quantity,
                                eta=best["delivery_eta"],
                                rating=best["rating"],
                            )
                        )
                s.update(
                    choices=picks,
                    max_total=cap,
                    extra=plan["exclude_allergens"],
                    diet=plan["diet"],
                    eta=plan["max_eta"],
                )
                await emit({"type": "comparison", "choices": picks})
                return await say(
                    "Which option should I add? You can also type ‘choose 1’.",
                    "compare",
                )
            priority = (
                "price"
                if any(w in t for w in ("cheapest", "lowest price", "cheaper"))
                else "delivery_eta"
                if any(w in t for w in ("fastest", "quickest"))
                else None
            )
            dish = sorted(
                candidates,
                key=lambda d: (
                    d[priority] if priority else 0,
                    -d["rating"],
                    d["price"],
                    d["delivery_eta"],
                    d["id"],
                ),
            )[0]
            await tool("get_menu", restaurant_id=dish["restaurant_id"])
            await tool(
                "add_to_cart",
                dish_id=dish["id"],
                quantity=quantity,
                max_total=cap,
                replace_dish_id=old["id"] if old else None,
                diet=plan["diet"],
                exclude_allergens=plan["exclude_allergens"],
                max_eta=plan["max_eta"],
            )
            s.update(
                max_total=cap,
                extra=plan["exclude_allergens"],
                diet=plan["diet"],
                eta=plan["max_eta"],
            )
            return await show()
        except ToolFailure as e:
            s.pop("confirmation_id", None)
            return await say(
                "I could not complete that cart change safely. " + str(e), "refusal"
            )
