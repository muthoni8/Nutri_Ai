"""Sample data so every template renders before the database and Gemini exist.

PLAN uses the shape the Gemini JSON response schema is expected to return,
so the templates will not need to change when real plans are plugged in.
Costs are not typed in: they are worked out from the price list in prices.py.
"""
import prices

USER = {"name": "Wanjiku"}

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

PROFILE = {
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


def _meal(type_, name, ingredients, kcal, p, c, f):
    # What a meal costs comes from the price list, per person (see prices.py).
    return {"type": type_, "name": name, "ingredients": ingredients, "cost_kes": prices.meal_cost(ingredients),
            "calories": kcal, "protein_g": p, "carbs_g": c, "fat_g": f}


_BREAKFASTS = [
    _meal("Breakfast", "Wimbi uji with milk", ["Millet flour 80g", "Milk 200ml", "Sugar 1 tsp"], 420, 14, 72, 8),
    _meal("Breakfast", "Boiled sweet potatoes & tea", ["Sweet potatoes 250g", "Tea with milk 250ml"], 390, 8, 80, 5),
    _meal("Breakfast", "Boiled eggs & bread", ["Eggs x2", "Brown bread 2 slices", "Tea 250ml"], 410, 20, 42, 16),
    _meal("Breakfast", "Arrowroots & tea", ["Arrowroots 250g", "Tea with milk 250ml"], 380, 6, 78, 4),
    # Free of milk and eggs, so a shuffle always has a safe breakfast for those allergies.
    _meal("Breakfast", "Boiled maize & bananas", ["Maize cob x1", "Bananas x2", "Black tea 250ml"], 400, 9, 88, 3),
    _meal("Breakfast", "Ndengu & sweet potatoes", ["Ndengu 80g", "Sweet potatoes 200g", "Black tea 250ml"], 430, 17, 84, 2),
]
_LUNCHES = [
    _meal("Lunch", "Githeri with avocado", ["Githeri mix 200g", "Onion & tomato", "Avocado 1/2"], 620, 22, 92, 18),
    _meal("Lunch", "Ugali, sukuma wiki & beans", ["Maize flour 150g", "Sukuma wiki 1 bunch", "Beans 100g"], 650, 24, 110, 10),
    _meal("Lunch", "Rice & ndengu stew", ["Rice 120g", "Ndengu 100g", "Tomato & onion"], 640, 26, 108, 9),
]
_SUPPERS = [
    _meal("Supper", "Ugali, omena & managu", ["Maize flour 150g", "Omena 100g", "Managu 1 bunch"], 680, 38, 98, 14),
    _meal("Supper", "Matoke stew with beans", ["Matoke 4 fingers", "Beans 100g", "Tomato & onion"], 610, 22, 104, 10),
    _meal("Supper", "Chapati & cabbage with eggs", ["Chapati x2", "Cabbage 1/4", "Eggs x2"], 660, 24, 82, 26),
]
_SNACKS = [
    _meal("Snack", "Banana", ["Banana x1"], 105, 1, 27, 0),
    _meal("Snack", "Pawpaw slice", ["Pawpaw 200g"], 85, 1, 22, 0),
    _meal("Snack", "Roasted maize", ["Maize cob x1"], 180, 5, 36, 2),
]

_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _build_days():
    days = []
    for i, day in enumerate(_DAYS):
        meals = [_BREAKFASTS[i % 4], _LUNCHES[i % 3], _SUPPERS[(i + 1) % 3], _SNACKS[i % 3]]
        totals = {k: sum(m[k] for m in meals) for k in ("cost_kes", "calories", "protein_g", "carbs_g", "fat_g")}
        days.append({"day": day, "meals": meals, "totals": totals})
    return days


_days = _build_days()

PLAN = {
    "id": 3,
    "title": "Week of 7 Dec 2026",
    "created_at": "4 Dec 2026",
    "weekly_budget_kes": PROFILE["weekly_budget_kes"],
    "total_cost_kes": 0,  # set below from the shopping list
    "avg_calories": round(sum(d["totals"]["calories"] for d in _days) / 7),
    "excluded_allergens": PROFILE["allergies"],
    "days": _days,
    "shopping_list": prices.shopping_list(_days),
}

# What the user actually spends is what they buy, so the total comes from the shopping list.
PLAN["total_cost_kes"] = sum(i["est_cost_kes"] for i in PLAN["shopping_list"])

PLAN_HISTORY = [
    {"id": 3, "title": "Week of 7 Dec 2026", "created_at": "4 Dec 2026", "total_cost_kes": PLAN["total_cost_kes"], "weekly_budget_kes": 2100, "avg_calories": PLAN["avg_calories"]},
    {"id": 2, "title": "Week of 30 Nov 2026", "created_at": "28 Nov 2026", "total_cost_kes": 1980, "weekly_budget_kes": 2000, "avg_calories": 2010},
    {"id": 1, "title": "Week of 23 Nov 2026", "created_at": "21 Nov 2026", "total_cost_kes": 1890, "weekly_budget_kes": 2000, "avg_calories": 1985},
]


def get_plan(plan_id):
    # TODO: replace with a SQLite query scoped to the logged-in user.
    if any(p["id"] == plan_id for p in PLAN_HISTORY):
        return {**PLAN, **next(p for p in PLAN_HISTORY if p["id"] == plan_id)}
    return None


def _has_allergen(meal, allergies):
    """True if any ingredient or the meal name mentions one of the allergies (simple word match)."""
    text = " ".join([meal["name"], *meal["ingredients"]]).lower()
    for a in allergies:
        words = [w.strip() for w in a.lower().replace("/", " ").split() if len(w.strip()) > 2]
        if any(w in text for w in words):
            return True
    return False


def shuffled_plan(seed, allergies=(), keep=None):
    """The latest plan with each day's meals picked at random (repeatable for the same seed).

    Meals that mention one of the user's allergies are left out. If no safe meal is
    left for a slot (say every snack has an allergen), that slot is skipped rather
    than risk serving it.
    keep maps (day index, meal type) to a meal name the user has already eaten:
    those slots stay as they are.
    TODO: once Gemini is in, a reshuffle can ask it for a fresh plan instead.
    """
    import random
    rng = random.Random(seed)
    pools = []
    for pool in (_BREAKFASTS, _LUNCHES, _SUPPERS, _SNACKS):
        pools.append([m for m in pool if not _has_allergen(m, allergies)])
    days = []
    for day in _DAYS:
        meals = [rng.choice(pool) for pool in pools if pool]
        for name in [n for (di, _), n in (keep or {}).items() if di == len(days)]:
            meal = find_meal(name)
            if meal:
                meals = [m for m in meals if m["type"] != meal["type"]] + [meal]
        meals.sort(key=lambda m: MEAL_ORDER.index(m["type"]))
        totals = {k: sum(m[k] for m in meals) for k in ("cost_kes", "calories", "protein_g", "carbs_g", "fat_g")}
        days.append({"day": day, "meals": meals, "totals": totals})
    shop = prices.shopping_list(days)
    return {**PLAN, "days": days, "excluded_allergens": list(allergies),
            "shopping_list": shop, "total_cost_kes": sum(i["est_cost_kes"] for i in shop),
            "avg_calories": round(sum(d["totals"]["calories"] for d in days) / 7)}


MEAL_ORDER = ["Breakfast", "Lunch", "Supper", "Snack"]


def find_meal(name):
    return next((m for pool in (_BREAKFASTS, _LUNCHES, _SUPPERS, _SNACKS) for m in pool if m["name"] == name), None)
