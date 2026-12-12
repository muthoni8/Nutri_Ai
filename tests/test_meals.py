"""The planner: allergies and diets, budgets, costs. No web requests, no Gemini."""
import pytest

import app as nutriai
import db
import meals
import prices


@pytest.fixture(autouse=True)
def priced():
    """Meal costs come from the foods table, as on every request."""
    with nutriai.app.app_context():
        prices.use_foods(db.load_foods())
        yield


def meal(name, *ingredients, typ="Supper"):
    return {"type": typ, "name": name, "ingredients": list(ingredients),
            "calories": 500, "protein_g": 20, "carbs_g": 70, "fat_g": 10}


@pytest.mark.parametrize("avoid, dish, unsafe", [
    (["Fish"], meal("Ugali and greens", "Maize flour 150g", "Omena 80g"), True),         # omena is fish
    (["Wheat / gluten"], meal("Supper", "Chapati x2", "Cabbage 100g"), True),            # chapati is wheat
    (["Vegan"], meal("Uji", "Millet flour 70g", "Milk 200ml"), True),
    (["Vegetarian"], meal("Githeri", "Githeri mix 200g"), False),
    (["Eggs"], meal("Egg stew", "Tomatoes 100g"), True),                                 # caught by its name
    (["Peanuts"], meal("Ugali, sukuma", "Maize flour 150g", "Sukuma wiki 100g"), False),
])
def test_allergies_and_diets_are_checked_against_the_foods(avoid, dish, unsafe):
    assert meals.is_unsafe(dish, avoid) is unsafe


def test_a_week_never_holds_what_the_person_avoids():
    avoid = ["Fish", "Eggs", "Milk"]
    slots, fits = meals.pick_week(seed=7, avoid=avoid, budget=5000)
    pools = meals.catalog()
    assert fits and len(slots) == 28
    assert not any(meals.is_unsafe(meals.find_meal(name, pools), avoid) for name in slots.values())


@pytest.mark.parametrize("budget, people", [(1500, 1), (3000, 2), (8000, 6)])
def test_a_week_stays_within_its_budget(budget, people):
    slots, fits = meals.pick_week(seed=3, budget=budget, people=people)
    _, _, total = meals.assemble(slots, people)
    assert fits and total <= budget


def test_a_tiny_budget_drops_snacks_before_main_meals():
    cheapest_full = meals.cheapest_week_cost()
    slots, fits = meals.pick_week(seed=1, budget=cheapest_full - 50)
    types = [t for (_, t) in slots]
    assert types.count("Snack") < 7
    assert all(types.count(t) == 7 for t in ("Breakfast", "Lunch", "Supper"))


def test_a_budget_below_the_cheapest_main_meals_is_reported():
    slots, fits = meals.pick_week(seed=1, budget=100)
    assert not fits
    assert not any(t == "Snack" for (_, t) in slots)  # still the least it could cost


def test_meals_already_eaten_are_kept():
    first, _ = meals.pick_week(seed=1, budget=5000)
    eaten = {(0, "Lunch"): first[(0, "Lunch")], (2, "Supper"): first[(2, "Supper")]}
    again, _ = meals.pick_week(seed=99, keep=eaten, budget=5000)
    assert all(again[k] == v for k, v in eaten.items())


def test_costs_come_from_the_price_list():
    beans = prices.FOODS["beans"]["kes"]
    assert prices.meal_cost(["Beans 1000g"]) == round(beans)
    assert prices.meal_cost(["Beans 500g", "Beans 500g"]) == round(beans)
    shopping = prices.shopping_list([{"meals": [meal("x", "Beans 250g")]}], people=4)
    assert shopping[0]["food"] == "beans" and shopping[0]["est_cost_kes"] == round(beans)
