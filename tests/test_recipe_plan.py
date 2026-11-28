import json
from io import StringIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from rag.recipe_plan import RecipePlanner, local_plan, parse_model_plan


class RecipePlanTest(unittest.TestCase):
    def test_gemini_plans_with_redacted_text_and_falls_back(self):
        planner = RecipePlanner(provider="gemini")
        query = "suggest something tangy for cook@example.com"
        plan = json.dumps({"search": "tangy recipes", "category": None, "ingredient": None})
        body = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": plan}]}}]}
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}, clear=True):
            with patch("rag.recipe_plan.urlopen", return_value=StringIO(json.dumps(body))) as request:
                self.assertEqual(planner.plan(query).search, "tangy recipes")
                sent = request.call_args.args[0]
                self.assertEqual(sent.get_header("X-goog-api-key"), "test-key")
                self.assertIn("[redacted]", sent.data.decode())
                self.assertNotIn("cook@example.com", sent.data.decode())
            with patch("rag.recipe_plan.urlopen", side_effect=TimeoutError):
                self.assertEqual(planner.plan(query).search, query)
        with patch.dict("os.environ", {}, clear=True), patch("rag.recipe_plan.urlopen") as request:
            self.assertEqual(RecipePlanner(provider="gemini").plan(query).search, query)
            request.assert_not_called()

    def test_dairy_search_uses_saved_ingredients_without_calling_ai(self):
        planner = RecipePlanner(provider="ollama")
        with patch("rag.recipe_plan.ollama_plan") as call:
            plan = planner.plan("recipes made with milk products")
            self.assertEqual(plan.category, "dairy")
            call.assert_not_called()
        for ingredients in ("plain yogurt", "Heavy cream", "milk powder", "Ice-cream", "oil or ghee"):
            self.assertTrue(plan.accepts(SimpleNamespace(links={"ingredients": (ingredients,)})))
        for ingredients in ("water, almond milk", "coconut cream, peas", "peanut butter", "butter beans",
                            "cream of tartar", "vegan cheese", "eggs, flour"):
            self.assertFalse(plan.accepts(SimpleNamespace(links={"ingredients": (ingredients,)})))
        self.assertIsNone(local_plan("recipes without dairy").category)
        self.assertIsNone(local_plan("dairy-free recipes").category)

    def test_non_vegetarian_search_uses_ingredients_without_calling_ai(self):
        planner = RecipePlanner(provider="ollama")
        with patch("rag.recipe_plan.ollama_plan") as call:
            for query in ("what are non vegetarian options", "non-vegetarian recipes", "non veg",
                          "what are non vegtarian options", "how many nonvegetarian recipes"):
                with self.subTest(query=query):
                    plan = planner.plan(query)
                    self.assertEqual(plan.category, "non-vegetarian")
                    for ingredients in ("boneless beef", "lobster tails", "goat trotters", "eggs, shrimp"):
                        self.assertTrue(plan.accepts(SimpleNamespace(links={"ingredients": (ingredients,)})))
                    for ingredients in ("potatoes, peas", "eggs, butter", "goat cheese", "vegan chicken", ""):
                        self.assertFalse(plan.accepts(SimpleNamespace(links={"ingredients": (ingredients,)})))
            call.assert_not_called()

    def test_local_constraints_check_source_fields(self):
        beef = local_plan("which recipie has cow meat")
        self.assertEqual(beef.ingredient, "beef")
        self.assertTrue(beef.accepts(SimpleNamespace(links={"ingredients": ("lean beef mince",)})))
        self.assertFalse(beef.accepts(SimpleNamespace(links={"ingredients": ("chicken",)})))
        dessert = local_plan("what are sweet options")
        self.assertTrue(dessert.accepts(SimpleNamespace(links={"tags": ("Dessert, Baking",)})))
        self.assertFalse(dessert.accepts(SimpleNamespace(links={"tags": ("Dinner",)})))
        vegan = local_plan("vegan options")
        self.assertFalse(vegan.accepts(SimpleNamespace(links={"tags": ("vegetarian",)})))
        self.assertIsNone(local_plan("recipes without beef").ingredient)

    def test_model_plan_allows_only_known_fields_and_values(self):
        plan = parse_model_plan('{"search":"tamarind rice","category":null,"ingredient":null}', "tangy rice")
        self.assertEqual(plan.search, "tamarind rice")
        for invalid in ({"search": "rice", "category": "private", "ingredient": None},
                        {"search": "beef", "category": "vegan", "ingredient": "beef"},
                        {"search": "rice", "category": None, "ingredient": None, "sql": "SELECT 1"}):
            with self.assertRaises(ValueError):
                parse_model_plan(json.dumps(invalid), "dinner ideas")

    def test_planner_uses_validated_ai_and_falls_back_on_failure(self):
        planner = RecipePlanner(provider="ollama")
        with patch("rag.recipe_plan.ollama_plan", return_value='{"search":"tamarind rice","category":null,"ingredient":null}') as call:
            self.assertEqual(planner.plan("something tangy with a bowl of rice please").ingredient, "rice")
            self.assertEqual(planner.plan("something tangy on a rainy day").search, "tamarind rice")
            call.assert_called_once()
        with patch("rag.recipe_plan.ollama_plan", side_effect=ValueError("offline")) as call:
            original = "something tangy on a rainy day"
            self.assertEqual(planner.plan(original).search, original)
            self.assertEqual(planner.plan(original).search, original)
            call.assert_called_once()
