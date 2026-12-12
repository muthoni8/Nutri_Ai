"""The meals NutriAI can plan with, the choices on the profile form, and the
planner that picks a week of meals within a budget.

Meal costs are never typed in: they are worked out from the food prices
(prices.FOODS, loaded from the database) each time they are needed, so a price
change shows up straight away. Meals Gemini makes for a plan join MEALS for
that plan (the `extra` arguments) and go through the same allergy and budget checks.
"""
import random
from datetime import timedelta

import prices

ACTIVITY_LEVELS = [
    ("sedentary", "Sedentary", "Little or no exercise, desk work"),
    ("light", "Lightly active", "Light exercise 1-3 days a week"),
    ("moderate", "Moderately active", "Exercise 3-5 days a week, on your feet a lot"),
    ("active", "Very active", "Hard exercise or manual work 6-7 days a week"),
    ("very_active", "Extra active", "Heavy manual labour or training twice a day"),
]

COMMON_ALLERGENS = ["Peanuts", "Milk", "Eggs", "Fish", "Shellfish", "Wheat / gluten", "Soy", "Tree nuts", "Sesame"]

DIETARY_RESTRICTIONS = ["Vegetarian", "Vegan", "No pork", "Halal", "Low salt", "Diabetic-friendly"]

KENYAN_STAPLES = [
    "Ugali (maize flour)", "Rice", "Chapati", "Githeri", "Beans", "Ndengu (green grams)",
    "Sukuma wiki", "Managu", "Terere", "Cabbage", "Omena", "Eggs", "Milk", "Sweet potatoes",
    "Arrowroots", "Matoke", "Uji (porridge)", "Avocado", "Bananas", "Pawpaw",
]

# The profile used for the demo account (see db.seed_demo).
SAMPLE_PROFILE = {
    "age": 29,
    "sex": "female",
    "weight_kg": 64,
    "height_cm": 162,
    "activity_level": "moderate",
    "allergies": ["Peanuts"],
    "restrictions": [],
    "weekly_budget_kes": 2100,
    "preferred_staples": ["Ugali (maize flour)", "Sukuma wiki", "Githeri", "Ndengu (green grams)", "Omena", "Uji (porridge)"],
}

MEAL_ORDER = ["Breakfast", "Lunch", "Supper", "Snack"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_NUMS = ("cost_kes", "calories", "protein_g", "carbs_g", "fat_g")


def _meal(type_, name, ingredients, kcal, p, c, f):
    return {"type": type_, "name": name, "ingredients": ingredients,
            "calories": kcal, "protein_g": p, "carbs_g": c, "fat_g": f}


MEALS = [
    _meal("Breakfast", "Wimbi uji with milk", ["Millet flour 80g", "Milk 200ml", "Sugar 1 tsp"], 420, 14, 72, 8),
    _meal("Breakfast", "Boiled sweet potatoes & tea", ["Sweet potatoes 250g", "Tea with milk 250ml"], 390, 8, 80, 5),
    _meal("Breakfast", "Boiled eggs & bread", ["Eggs x2", "Brown bread 2 slices", "Tea 250ml"], 410, 20, 42, 16),
    _meal("Breakfast", "Arrowroots & tea", ["Arrowroots 250g", "Tea with milk 250ml"], 380, 6, 78, 4),
    # Free of milk and eggs, so there is always a safe breakfast for those allergies.
    _meal("Breakfast", "Boiled maize & bananas", ["Maize cob x1", "Bananas x2", "Black tea 250ml"], 400, 9, 88, 3),
    _meal("Breakfast", "Ndengu & sweet potatoes", ["Ndengu 80g", "Sweet potatoes 200g", "Black tea 250ml"], 430, 17, 84, 2),
    _meal("Lunch", "Githeri with avocado", ["Githeri mix 200g", "Onion & tomato", "Avocado 1/2"], 620, 22, 92, 18),
    _meal("Lunch", "Ugali, sukuma wiki & beans", ["Maize flour 150g", "Sukuma wiki 1 bunch", "Beans 100g"], 650, 24, 110, 10),
    _meal("Lunch", "Rice & ndengu stew", ["Rice 120g", "Ndengu 100g", "Tomato & onion"], 640, 26, 108, 9),
    _meal("Supper", "Ugali, omena & managu", ["Maize flour 150g", "Omena 100g", "Managu 1 bunch"], 680, 38, 98, 14),
    _meal("Supper", "Matoke stew with beans", ["Matoke 4 fingers", "Beans 100g", "Tomato & onion"], 610, 22, 104, 10),
    _meal("Supper", "Chapati & cabbage with eggs", ["Chapati x2", "Cabbage 1/4", "Eggs x2"], 660, 24, 82, 26),
    _meal("Snack", "Banana", ["Banana x1"], 105, 1, 27, 0),
    _meal("Snack", "Pawpaw slice", ["Pawpaw 200g"], 85, 1, 22, 0),
    _meal("Snack", "Roasted maize", ["Maize cob x1"], 180, 5, 36, 2),
]


# Foods that each allergy or diet rules out. Matching meal names and ingredient
# words alone misses cases like omena for a fish allergy or chapati for wheat,
# so the foods actually in a meal are checked too.
AVOID_FOODS = {
    "milk": {"milk"},
    "eggs": {"eggs"},
    "fish": {"omena"},
    "wheat / gluten": {"wheat_flour", "bread"},
    "vegetarian": {"omena"},
    "vegan": {"omena", "milk", "eggs"},
}


def is_unsafe(meal, avoid):
    """True if the meal holds a food that one of `avoid` (allergies and diets) rules out.

    Known allergies and diets are checked against the foods in the meal, and every
    one (including an allergy the user typed in) against the meal's words.
    """
    foods = {k for line in meal["ingredients"] for k, _ in prices.ingredient_parts(line)}
    text = " ".join([meal["name"], *meal["ingredients"]]).lower()
    for a in avoid:
        if foods & AVOID_FOODS.get(a.strip().lower(), set()):
            return True
        words = [w.strip() for w in a.lower().replace("/", " ").split() if len(w.strip()) > 2]
        if any(w.rstrip("s") in text for w in words):  # "eggs" also catches "egg"
            return True
    return False


def catalog(extra=()):
    """Every meal with what it costs per person at today's prices, by meal type.

    `extra` are meals made for one plan (by Gemini); they come first, so a name
    they share with a built-in meal means theirs.
    """
    pools = {t: [] for t in MEAL_ORDER}
    seen = set()
    for m in [*extra, *MEALS]:
        if m["name"] in seen or m["type"] not in pools:
            continue
        seen.add(m["name"])
        pools[m["type"]].append({**m, "cost_kes": prices.meal_cost(m["ingredients"])})
    return pools


def find_meal(name, pools=None):
    pools = pools or catalog()
    return next((m for pool in pools.values() for m in pool if m["name"] == name), None)


def _safe_pools(avoid, extra=()):
    return {t: [m for m in pool if not is_unsafe(m, avoid)] for t, pool in catalog(extra).items()}


def week_cost(picks, people=1):
    """What a week of meals (7 lists of meals) costs to buy, for `people`."""
    return sum(i["est_cost_kes"] for i in prices.shopping_list([{"meals": m} for m in picks], people))


def cheapest_week_cost(avoid=(), people=1, extra=()):
    """The least a week can cost: the cheapest safe meal in every slot, every day."""
    day = [min(pool, key=lambda m: m["cost_kes"]) for pool in _safe_pools(avoid, extra).values() if pool]
    return week_cost([day] * 7, people)


def _fit_budget(picks, pools, budget, people, locked):
    """Swap meals for cheaper ones until the week costs no more than `budget`.

    Each step takes the swap that saves the most, moving a meal down only to the
    next-cheapest option in its slot, so the week keeps as much variety as it can.
    Meals in `locked` (already eaten) are never swapped. Returns True if it fits.
    """
    while week_cost(picks, people) > budget:
        best = None
        for di, meals in enumerate(picks):
            for mi, m in enumerate(meals):
                if (di, m["type"]) in locked:
                    continue
                cheaper = [x for x in pools[m["type"]] if x["cost_kes"] < m["cost_kes"]]
                if not cheaper:
                    continue
                step = max(cheaper, key=lambda x: x["cost_kes"])
                if best is None or m["cost_kes"] - step["cost_kes"] > best[0]:
                    best = (m["cost_kes"] - step["cost_kes"], di, mi, step)
        if best is None:
            # Every meal is already the cheapest it can be. On a very small budget, go
            # without snacks (the dearest first) before giving up; main meals always stay.
            snacks = [(m["cost_kes"], di, mi) for di, meals in enumerate(picks) for mi, m in enumerate(meals)
                      if m["type"] == "Snack" and (di, "Snack") not in locked]
            if not snacks:
                return False
            _, di, mi = max(snacks)
            del picks[di][mi]
            continue
        _, di, mi, step = best
        picks[di][mi] = step
    return True


def pick_week(seed=None, avoid=(), keep=None, budget=2100, people=1, extra=(), start_with=None):
    """Choose a week of meals that costs no more than `budget` for `people`.

    start_with, if given, is the week to begin from ({(day, type): meal name},
    e.g. Gemini's plan). Otherwise seed None gives the standard week and any other
    seed picks meals at random (the same seed always gives the same week).
    `extra` meals join the built-in ones. Meals that `avoid` (allergies and diets)
    rules out are never used; if no safe meal is left for a slot, that slot is
    skipped rather than risk serving it. keep maps (day index, meal type) to a meal
    the user has already eaten: those stay as they are.
    Returns ({(day index, meal type): meal name}, fits). On a very small budget
    snacks are left out; if even the cheapest main meals cost more than the budget,
    those are used and fits is False.
    """
    rng = random.Random(seed if seed is not None else 0)
    pools = _safe_pools(avoid, extra)
    all_meals = catalog(extra)
    builtin = catalog()
    picks = []
    for i in range(7):
        meals = []
        for t in MEAL_ORDER:
            if not pools[t]:
                continue
            wanted = find_meal((start_with or {}).get((i, t)), all_meals) if start_with else None
            if wanted is not None and wanted in pools[t]:
                meals.append(wanted)
            elif seed is None and not start_with:
                standard = builtin[t][{"Breakfast": i % 4, "Lunch": i % 3, "Supper": (i + 1) % 3, "Snack": i % 3}[t]]
                meals.append(standard if standard in pools[t] else rng.choice(pools[t]))
            else:
                meals.append(rng.choice(pools[t]))
        for (di, _), name in (keep or {}).items():
            meal = find_meal(name, all_meals)
            if di == i and meal:
                meals = [m for m in meals if m["type"] != meal["type"]] + [meal]
        picks.append(meals)
    fits = _fit_budget(picks, pools, budget, people, set(keep or {}))
    return {(di, m["type"]): m["name"] for di, meals in enumerate(picks) for m in meals}, fits


def assemble(slots, people=1, start=None, extra=()):
    """Turn {(day index, meal type): meal name} into days, a shopping list and a total,
    priced at today's prices. Costs are for the whole household; calories and
    macros stay per person. Meals no longer on the menu are left out.
    With a start date, days are named from it (a week starting Wednesday runs to Tuesday)."""
    pools = catalog(extra)
    per_person, days = [], []
    for di in range(7):
        name = (start + timedelta(days=di)).strftime("%A") if start else DAYS[di]
        meals = [find_meal(slots[(di, t)], pools) for t in MEAL_ORDER if (di, t) in slots]
        meals = [m for m in meals if m]
        per_person.append(meals)
        meals = [{**m, "cost_kes": m["cost_kes"] * people} for m in meals]
        days.append({"day": name, "meals": meals, "totals": {k: sum(m[k] for m in meals) for k in _NUMS}})
    shop = prices.shopping_list([{"meals": m} for m in per_person], people)
    return days, shop, sum(i["est_cost_kes"] for i in shop)
