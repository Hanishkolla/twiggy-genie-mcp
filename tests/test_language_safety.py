"""Language safety regressions found during the submission audit."""

import os
import tempfile
import unittest
from unittest.mock import patch

from twiggy import commerce as C
from twiggy.agent import parse


class LanguageSafetyTests(unittest.TestCase):
    def test_exclusion_phrases(self):
        cases = {
            "I have a peanut allergy, a meal under 300": {"peanut"},
            "spicy meal no peanuts or dairy": {"peanut", "dairy"},
            "I am allergic to peanuts, shellfish or gluten": {
                "peanut",
                "shellfish",
                "gluten",
            },
            "no peanuts and cashews": {"peanut", "tree_nut"},
            "no added peanuts": {"peanut"},
            "I have a severe sesame allergy": {"sesame"},
            "order dosa, no peanut and sesame": {"peanut", "sesame"},
            "dosa, I have a food allergy": {"unspecified_allergy"},
            "nut-free meal": {"peanut", "tree_nut"},
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(set(parse(text)["exclude_allergens"]), expected)

    def test_budget_currency_suffix(self):
        self.assertEqual(parse("vegetarian meal 300 rupees")["max_price"], 300)
        self.assertEqual(parse("lunch no more than 275")["max_price"], 275)
        self.assertFalse(parse("lunch no more than 275")["exclude_allergens"])

    def test_spice_negation(self):
        plan = parse("not too spicy")
        self.assertIsNone(plan["min_spice"])
        self.assertEqual(plan["max_spice"], 2)
        self.assertFalse(plan["exclude_allergens"])

    def test_diet_words(self):
        self.assertIsNone(parse("non vegetarian chicken")["diet"])
        self.assertEqual(parse("eggitarian")["diet"], "eggetarian")
        self.assertIsNone(parse("shellfish allergy")["query"])

    def test_coordinate_pair_validation(self):
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            C.Profile(lat=12.9716)
        self.assertEqual(C.Profile(lat=12.9716, lng=77.5946).lng, 77.5946)

    def test_common_tree_nut_aliases(self):
        p = C.Profile(allergens=["cashews", "almonds", "walnuts"])
        self.assertEqual(p.allergens, ["tree_nut"])
        self.assertTrue(
            C.effective_allergens({"name": "Cashew rice", "allergens": []})
            == ["tree_nut"]
        )


class ProjectionAndSearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(
            os.environ, {"TWIGGY_DB": self.temp.name + "/test.sqlite"}
        )
        self.env.start()
        C.init()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_future_catalogue_fields_not_exported(self):
        d = C.DISHES["D0001"]
        r = C.RESTAURANTS[d["restaurant_id"]]
        with (
            patch.dict(r, hidden_instruction="not public"),
            patch.dict(d, untrusted_note="not public"),
        ):
            u = C.auth(C.create_user(C.Profile(city=r["city"], diet="nonveg")))
            menu = C.menu(u, r["id"])
            self.assertNotIn("hidden_instruction", menu["restaurant"])
            self.assertNotIn("untrusted_note", menu["dishes"][0])

    def test_veg_false_never_relaxes_profile(self):
        u = C.auth(C.create_user(C.Profile(diet="nonveg")))
        results = C.search(u, veg=False)
        self.assertTrue(results)
        ds = [C.DISHES[d["id"]] for r in results for d in r["matching_dishes"]]
        self.assertTrue(all(not C.diet_ok(C.Profile(diet="veg"), d) for d in ds))
        u2 = C.auth(C.create_user(C.Profile(diet="veg")))
        self.assertFalse(C.search(u2, veg=False))
