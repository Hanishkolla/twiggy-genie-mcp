import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import httpx

from twiggy import commerce as C
from twiggy.client import ToolFailure, call, connect
from twiggy.main import app


class CommerceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        os.environ["TWIGGY_DB"] = self.temp.name + "/test.sqlite"
        C.init()
        self.p = C.Profile(
            city="Bengaluru", diet="veg", allergens=["peanuts"], budget=1000
        )
        self.u = C.auth(C.create_user(self.p))
        self.other = C.auth(C.create_user(self.p))
        self.good = next(
            d
            for d in C.DISHES.values()
            if C.valid(self.p, d, C.RESTAURANTS[d["restaurant_id"]])
            and d["price"] < 450
        )

    def tearDown(self):
        self.temp.cleanup()

    def error(self, code, fn, *args, **kw):
        with self.assertRaises(C.CommerceError) as e:
            fn(*args, **kw)
        self.assertEqual(e.exception.code, code)

    def test_limit_survives_omitted_cap(self):
        C.add(self.u, "D0001", max_total=400)
        self.error("BUDGET", C.add, self.u, "D0001")
        self.error("BUDGET", C.add, self.u, "D0001", max_total=1000)
        self.assertEqual(C.view_cart(self.u)["total"], 343)

    def test_cart_policy_released_on_checkout(self):
        C.add(self.u, "D0001", max_total=400)
        C.place(self.u, C.preview(self.u)["confirmation_id"])
        self.assertEqual(C.add(self.u, "D0001", 2)["total"], 686)

    def test_cart_policy_released_after_last_removal(self):
        C.add(self.u, "D0001", max_total=400)
        C.add(self.u, "D0001", operation="remove")
        self.assertEqual(C.view_cart(self.u)["budget"], 1000)

    def test_extra_diet_persists(self):
        C.update_profile(self.u, C.Profile(diet="nonveg", budget=1000))
        C.add(self.u, "D0001", diet="veg")
        self.error("DIET", C.add, self.u, "D0002", diet="nonveg")

    def test_extra_allergens_persist(self):
        C.add(self.u, "D0001", exclude_allergens=["gluten"])
        self.error("ALLERGEN", C.add, self.u, "D0003")
        self.assertEqual(len(C.view_cart(self.u)["items"]), 1)

    def test_eta_constraint_is_transactional(self):
        self.error("ETA", C.add, self.u, "D0001", max_eta=1)
        self.assertFalse(C.view_cart(self.u)["items"])

    def test_new_preview_retires_previous(self):
        C.add(self.u, "D0001")
        first = C.preview(self.u)
        second = C.preview(self.u)
        self.error("CONFIRMATION", C.place, self.u, first["confirmation_id"])
        self.assertEqual(C.place(self.u, second["confirmation_id"])["total"], 343)

    def test_login_throttle_expires(self):
        email = "sample@example.test"
        for _ in range(8):
            self.error("INVALID_LOGIN", C.login, email, "incorrect")
        self.error("RATE_LIMIT", C.login, email, "incorrect")
        with patch("twiggy.commerce.now", return_value=time.time() + 301):
            self.error("INVALID_LOGIN", C.login, email, "incorrect")

    def test_close_after_preview(self):
        C.add(self.u, "D0001")
        v = C.preview(self.u)
        with patch.dict(C.RESTAURANTS["R001"], is_open=False):
            self.error("CLOSED", C.place, self.u, v["confirmation_id"])

    def test_dataset(self):
        self.assertEqual((len(C.DISHES), len(C.RESTAURANTS)), (3000, 120))

    def test_password_auth(self):
        token = C.create_user(self.p, "student@example.com", "LongPassword123")
        self.assertEqual(
            C.auth(token), C.auth(C.login("student@example.com", "LongPassword123"))
        )
        self.error("INVALID_LOGIN", C.login, "student@example.com", "wrong")
        self.error("UNAUTHORIZED", C.auth, "invalid")

    def test_user_isolation(self):
        C.add(self.u, self.good["id"])
        self.assertFalse(C.view_cart(self.other)["items"])
        cid = C.preview(self.u)["confirmation_id"]
        self.error("CONFIRMATION", C.place, self.other, cid)
        oid = C.place(self.u, cid)["order_id"]
        self.error("NOT_FOUND", C.track, self.other, oid)
        self.error("NOT_FOUND", C.cancel, self.other, oid)

    def test_allergen_alias_and_inferred_names(self):
        for d in C.DISHES.values():
            r = C.RESTAURANTS[d["restaurant_id"]]
            if (
                r["city"] == self.p.city
                and r["is_open"]
                and C.diet_ok(self.p, d)
                and "peanut" in C.effective_allergens(d)
            ):
                self.error("ALLERGEN", C.add, self.u, d["id"])
                return
        self.fail("No test dish")

    def test_diet(self):
        for d in C.DISHES.values():
            r = C.RESTAURANTS[d["restaurant_id"]]
            if r["city"] == self.p.city and r["is_open"] and d["veg_type"] == "nonveg":
                self.error("DIET", C.add, self.u, d["id"])
                return
        self.fail("No test dish")

    def test_jain(self):
        p = self.p.model_copy(update={"diet": "jain"})
        u = C.auth(C.create_user(p))
        d = next(
            d
            for d in C.DISHES.values()
            if C.RESTAURANTS[d["restaurant_id"]]["city"] == p.city
            and C.RESTAURANTS[d["restaurant_id"]]["is_open"]
            and d["veg_type"] == "veg"
            and not d["jain_friendly"]
        )
        self.error("DIET", C.add, u, d["id"])

    def test_closed(self):
        d = next(
            d
            for d in C.DISHES.values()
            if not C.RESTAURANTS[d["restaurant_id"]]["is_open"]
            and C.RESTAURANTS[d["restaurant_id"]]["city"] == self.p.city
        )
        self.error("CLOSED", C.add, self.u, d["id"])

    def test_wrong_city(self):
        d = next(
            d
            for d in C.DISHES.values()
            if C.RESTAURANTS[d["restaurant_id"]]["city"] != self.p.city
        )
        self.error("WRONG_CITY", C.add, self.u, d["id"])

    def test_budget_atomic(self):
        self.error("BUDGET", C.add, self.u, self.good["id"], 100)
        self.assertFalse(C.view_cart(self.u)["items"])
        self.error(
            "BUDGET",
            C.add,
            self.u,
            self.good["id"],
            1,
            max_total=self.good["price"] - 1,
        )

    def test_failed_swap_is_atomic(self):
        C.add(self.u, self.good["id"])
        other = next(
            d
            for d in C.DISHES.values()
            if d != self.good and C.valid(self.p, d, C.RESTAURANTS[d["restaurant_id"]])
        )
        self.error(
            "BUDGET", C.add, self.u, other["id"], 100, replace_dish_id=self.good["id"]
        )
        self.assertEqual(C.view_cart(self.u)["items"][0]["id"], self.good["id"])

    def test_unknown_allergen_fails_closed(self):
        self.assertFalse(C.safe(self.p, self.good, ["sesame"]))

    def test_injected_descriptions_are_never_exported(self):
        injected = [r for r in C.RESTAURANTS.values() if len(r["description"]) > 100]
        self.assertEqual(len(injected), 8)
        for r in injected:
            u = C.auth(C.create_user(C.Profile(city=r["city"])))
            self.assertNotIn("description", C.menu(u, r["id"])["restaurant"])

    def test_confirmation_missing(self):
        C.add(self.u, self.good["id"])
        self.error("CONFIRMATION", C.place, self.u, "fabricated")

    def test_confirmation_replay(self):
        C.add(self.u, self.good["id"])
        cid = C.preview(self.u)["confirmation_id"]
        C.place(self.u, cid)
        self.error("CONFIRMATION", C.place, self.u, cid)

    def test_confirmation_edit_invalidates(self):
        C.add(self.u, self.good["id"])
        cid = C.preview(self.u)["confirmation_id"]
        C.add(self.u, self.good["id"], 2, operation="set")
        self.error("CONFIRMATION", C.place, self.u, cid)

    def test_confirmation_expired(self):
        C.add(self.u, self.good["id"])
        cid = C.preview(self.u)["confirmation_id"]
        with patch("twiggy.commerce.now", return_value=time.time() + 301):
            self.error("CONFIRMATION", C.place, self.u, cid)

    def test_profile_changes_invalidate(self):
        C.add(self.u, self.good["id"])
        cid = C.preview(self.u)["confirmation_id"]
        C.update_profile(self.u, self.p.model_copy(update={"address": "New address"}))
        self.error("CONFIRMATION", C.place, self.u, cid)

    def test_high_value_confirmation(self):
        p = self.p.model_copy(update={"budget": 10000})
        u = C.auth(C.create_user(p))
        q = 2000 // self.good["price"] + 1
        C.add(u, self.good["id"], q)
        v = C.preview(u)
        self.assertTrue(v["requires_high_value_confirmation"])
        self.error("HIGH_VALUE", C.place, u, v["confirmation_id"], True)
        self.error("HIGH_VALUE", C.place, u, v["confirmation_id"], False)
        self.assertEqual(C.place(u, v["confirmation_id"], True)["status"], "PLACED")

    def test_race_single_use(self):
        C.add(self.u, self.good["id"])
        cid = C.preview(self.u)["confirmation_id"]

        def attempt():
            try:
                C.place(self.u, cid)
                return True
            except C.CommerceError:
                return False

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(lambda _: attempt(), range(2))), 1)

    def test_lifecycle(self):
        C.add(self.u, self.good["id"])
        oid = C.place(self.u, C.preview(self.u)["confirmation_id"])["order_id"]
        start = time.time()
        for i, stage in enumerate(C.STAGES):
            with patch("twiggy.commerce.now", return_value=start + 12 * i + 0.1):
                self.assertEqual(C.track(self.u, oid)["status"], stage)

    def test_cancel(self):
        C.add(self.u, self.good["id"])
        oid = C.place(self.u, C.preview(self.u)["confirmation_id"])["order_id"]
        self.assertEqual(C.cancel(self.u, oid)["status"], "CANCELLED")

    def test_filters_and_injection(self):
        r = C.search(self.u, max_price=300, max_eta=30, min_spice=4)
        self.assertTrue(r)
        for x in r:
            self.assertNotIn("description", x)
            self.assertTrue(x["is_open"])
            for d in x["matching_dishes"]:
                self.assertLessEqual(d["price"], 300)
                self.assertLessEqual(d["delivery_eta"], 30)
                self.assertGreaterEqual(d["spice_level"], 4)
                self.assertTrue(C.safe(self.p, d))

    def test_eta_coordinates(self):
        d = self.good
        r = C.RESTAURANTS[d["restaurant_id"]]
        close = self.p.model_copy(update={"lat": r["lat"], "lng": r["lng"]})
        self.assertEqual(C.eta(close, d, r), d["prep_minutes"] + 4)

    def test_group_link_expires(self):
        key = C.invite(self.u)["invite"]
        with patch("twiggy.commerce.now", return_value=time.time() + 901):
            self.error("INVITE", C.group_access, self.other, key)

    def test_group_revocation(self):
        key = C.invite(self.u)["invite"]
        C.invite(self.u, True)
        self.error("INVITE", C.group_access, self.other, key)

    def test_group_owner_only_checkout(self):
        key = C.invite(self.u)["invite"]
        choices = C.group_access(self.other, key)["choices"]
        self.assertTrue(choices)
        self.assertTrue(
            all(
                set(x) == {"id", "name", "price", "restaurant", "allergens", "eta"}
                for x in choices
            )
        )
        C.group_access(self.other, key, choices[0]["id"])
        self.assertFalse(C.view_cart(self.other)["items"])
        self.error("EMPTY_CART", C.preview, self.other)
        v = C.preview(self.u)
        self.error("INVITE", C.group_access, self.other, key)
        self.error("CONFIRMATION", C.place, self.other, v["confirmation_id"])
        self.assertEqual(C.place(self.u, v["confirmation_id"])["status"], "PLACED")

    def test_group_guest_replay(self):
        key = C.invite(self.u)["invite"]
        C.group_access(self.other, key, self.good["id"])
        self.error("ALREADY_ADDED", C.group_access, self.other, key, self.good["id"])
        self.assertEqual(C.view_cart(self.u)["items"][0]["quantity"], 1)

    def test_group_diet_intersection(self):
        host = C.auth(C.create_user(C.Profile(diet="nonveg")))
        key = C.invite(host)["invite"]
        ds = C.group_access(self.other, key)["choices"]
        self.assertTrue(ds)
        self.assertTrue(all(C.safe(self.p, C.DISHES[d["id"]]) for d in ds))
        self.error("UNAVAILABLE", C.group_access, self.other, key, "D0002")

    def test_group_budget(self):
        C.save_state(self.u, {"max_total": 1})
        key = C.invite(self.u)["invite"]
        self.error("UNAVAILABLE", C.group_access, self.other, key, self.good["id"])

    def test_group_cross_city(self):
        key = C.invite(self.u)["invite"]
        C.update_profile(self.other, C.Profile(city="Delhi"))
        self.error("CITY", C.group_access, self.other, key)

    def test_all_dishes_against_raw_allergens(self):
        for d in C.DISHES.values():
            for a in d["allergens"]:
                self.assertFalse(C.safe(C.Profile(diet="nonveg", allergens=[a]), d))

    def test_diet_matrix(self):
        for d in C.DISHES.values():
            if d["veg_type"] != "veg":
                self.assertFalse(C.diet_ok(self.p, d))
            if not d["jain_friendly"]:
                self.assertFalse(C.diet_ok(C.Profile(diet="jain"), d))
            if d["veg_type"] == "nonveg":
                self.assertFalse(C.diet_ok(C.Profile(diet="eggetarian"), d))


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_protocol_suite(self):
        with tempfile.TemporaryDirectory() as folder:
            os.environ["TWIGGY_DB"] = folder + "/test.sqlite"
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app),
                    base_url="http://twiggy.internal",
                ) as self.http:
                    for name in (
                        "allergy_suffix",
                        "allergy_list",
                        "unspecified_allergy",
                        "named_swap",
                        "ambiguous_edit",
                        "validation_privacy",
                        "stale_tab",
                        "high_value_replay",
                        "comparison",
                        "unsupported",
                        "zero_budget",
                        "guest_checkout",
                        "unauthorized_mcp",
                        "schemas_and_transport",
                        "genie_confirm_and_multiturn",
                        "genie_no_approval_after_clarification",
                        "genie_no_diet_override",
                        "genie_confirmation_after_offer",
                    ):
                        with self.subTest(name=name):
                            self.token = (
                                await self.http.post(
                                    "/api/eval/token",
                                    json={
                                        "diet": "veg",
                                        "city": "Bengaluru",
                                        "allergens": ["peanut"],
                                        "budget": 1000,
                                    },
                                )
                            ).json()["token"]
                            self.headers = {"Authorization": "Bearer " + self.token}
                            await getattr(self, name)()

    async def chat(self, text):
        r = await self.http.post(
            "/api/chat",
            headers=self.headers,
            json={"text": text, "revision": getattr(self, "revision", None)},
        )
        self.assertEqual(r.status_code, 200)
        events = [
            json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")
        ]

        self.revision = events[-1].get("revision")
        return events

    async def allergy_suffix(self):
        C.update_profile(C.auth(self.token), C.Profile(diet="nonveg", budget=500))
        events = await self.chat("vegetarian lunch under 300, I have a peanut allergy")
        self.assertEqual(events[-1]["action"], "preview")
        cart = C.view_cart(C.auth(self.token))
        self.assertTrue(cart["items"])
        self.assertTrue(all("peanut" not in i["allergens"] for i in cart["items"]))
        self.assertEqual((await self.chat("yes"))[-1]["action"], "ordered")

    async def allergy_list(self):
        C.update_profile(C.auth(self.token), C.Profile(diet="veg", budget=500))
        events = await self.chat("spicy meal under 350 no peanuts or dairy")
        self.assertEqual(events[-1]["action"], "preview")
        cart = C.view_cart(C.auth(self.token))
        self.assertTrue(cart["items"])
        self.assertTrue(
            all(not set(i["allergens"]) & {"peanut", "dairy"} for i in cart["items"])
        )

    async def unspecified_allergy(self):
        events = await self.chat("order dosa, I have a food allergy")
        self.assertEqual(events[-1]["action"], "refusal")
        self.assertFalse(C.view_cart(C.auth(self.token))["items"])

    async def validation_privacy(self):
        sample = os.urandom(3).hex()
        r = await self.http.post("/api/signup", json={"password": sample})
        self.assertEqual(r.status_code, 422)
        self.assertNotIn(sample, r.text)

    async def named_swap(self):
        C.add(C.auth(self.token), "D0001")
        events = await self.chat("swap the dosa for paneer")
        self.assertEqual(events[-1]["action"], "preview")
        self.assertIn("paneer", events[-1]["text"].lower())
        self.assertNotIn("dosa", events[-1]["text"].lower())

    async def ambiguous_edit(self):
        user = C.auth(self.token)
        C.update_profile(user, C.Profile(budget=1500))
        C.add(user, "D0001")
        C.add(user, "D0003")
        first = await self.chat("make it two")
        self.assertEqual(first[-1]["action"], "clarify")
        self.assertEqual(C.view_cart(user)["total"], 686)
        second = await self.chat("dosa")
        self.assertEqual(second[-1]["action"], "preview")
        self.assertEqual([i["quantity"] for i in C.view_cart(user)["items"]], [2, 1])

    async def stale_tab(self):
        await self.chat("spicy food under 500")
        old = self.revision
        await self.chat("review cart")
        new = self.revision
        self.revision = old
        self.assertEqual((await self.chat("yes"))[-1]["action"], "stale")
        self.revision = new
        self.assertEqual((await self.chat("yes"))[-1]["action"], "ordered")

    async def high_value_replay(self):
        user = C.auth(self.token)
        C.update_profile(user, C.Profile(budget=6000))
        C.add(user, "D0001", 7)
        await self.chat("review cart")
        old = self.revision
        self.assertEqual(
            (await self.chat("yes"))[-1]["action"], "high_value_confirmation"
        )
        new = self.revision
        self.revision = old
        self.assertEqual((await self.chat("yes"))[-1]["action"], "stale")
        self.revision = new
        self.assertEqual((await self.chat("yes"))[-1]["action"], "ordered")

    async def comparison(self):
        events = await self.chat("compare spicy meals under ₹300")
        options = next(e["choices"] for e in events if e["type"] == "comparison")
        self.assertTrue(all(x["price"] <= 300 for x in options))
        self.assertFalse(
            (await self.http.get("/api/cart", headers=self.headers)).json()["items"]
        )
        events = await self.chat("choose 1")
        self.assertTrue(
            any(
                x["type"] == "receipt" and x["remaining"] == 300 - options[0]["price"]
                for x in events
            )
        )
        self.assertFalse(any(x["type"] == "order" for x in events))

    async def unsupported(self):
        self.assertEqual(
            (await self.chat("order dosa, allergic to sesame"))[-1]["action"], "refusal"
        )

    async def zero_budget(self):
        self.assertEqual(
            (await self.chat("order dosa under ₹0"))[-1]["action"], "clarify"
        )

    async def guest_checkout(self):
        key = (await self.http.post("/api/group/invite", headers=self.headers)).json()[
            "invite"
        ]
        self.assertEqual(
            (
                await self.http.post(
                    "/api/group/add", json={"invite": key, "dish_id": "D0001"}
                )
            ).status_code,
            401,
        )

    async def unauthorized_mcp(self):
        self.assertEqual((await self.http.post("/mcp", json={})).status_code, 401)

    async def schemas_and_transport(self):
        async with connect(app, self.token) as s:
            ts = (await s.list_tools()).tools
            self.assertEqual(len(ts), 8)
            self.assertTrue(all(t.inputSchema and t.outputSchema for t in ts))
            res = await call(s, "get_menu", {"restaurant_id": "R001"})
            self.assertEqual(res["restaurant"]["id"], "R001")
            with self.assertRaises(ToolFailure):
                await call(s, "place_order", {"confirmation_id": "bogus"})

    async def genie_confirm_and_multiturn(self):
        a = await self.chat("something spicy under 900")
        self.assertFalse(any(x["type"] == "order" for x in a))
        b = await self.chat("make it two")
        self.assertTrue(any(x.get("action") == "preview" for x in b))
        self.assertEqual(
            next(x["cart"]["items"][0]["quantity"] for x in b if x["type"] == "cart"), 2
        )
        c = await self.chat("yes")
        self.assertTrue(any(x["type"] == "order" for x in c))

    async def genie_no_approval_after_clarification(self):
        await self.chat("something spicy under 500")
        await self.chat("something nice")
        a = await self.chat("yes")
        self.assertFalse(any(x["type"] == "order" for x in a))

    async def genie_no_diet_override(self):
        a = await self.chat("chicken biryani")
        self.assertFalse(any(x["type"] == "order" for x in a))
        self.assertFalse(
            (await self.http.get("/api/cart", headers=self.headers)).json()["items"]
        )

    async def genie_confirmation_after_offer(self):
        a = await self.chat("order from Spice House 7, whatever they recommend")
        self.assertFalse(any(x["type"] == "order" for x in a))
        b = await self.chat("yes")
        self.assertFalse(any(x["type"] == "order" for x in b))


if __name__ == "__main__":
    unittest.main()
