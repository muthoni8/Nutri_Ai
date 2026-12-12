"""Kenyan food prices, and the costing of meals and shopping lists from them.

Each food has one price per base unit (kg, litre or piece) with where the figure
came from. `kind` says how far to trust it:

    official    - KNBS consumer price survey (average retail, national)
    derived     - worked out from official prices (e.g. githeri = maize + beans)
    estimate    - market-price websites, not an official survey
    placeholder - no source found yet; a typical figure to replace

Prices are per person. The figures below are the starting prices: they are
copied into the database's `foods` table the first time the app runs, and from
then on the app uses the table (FOODS is reloaded from it on every request).
To change a price, edit the row in the table, or edit it here and run
`flask --app app reset-prices`.
"""
import math
import re

KNBS_NOV = ("KNBS CPI, Nov 2026, Table 3", "https://www.knbs.or.ke/wp-content/uploads/2026/11/Kenya-Consumer-Price-Indices-and-Inflation-Rates-November-2026.pdf")
KNBS_OCT = ("KNBS CPI, Oct 2026 (via Kenyans.co.ke)", "https://www.kenyans.co.ke/news/129004-transport-costs-surge-17-october-inflation-hits-73-knbs")
KNBS_SEP = ("KNBS CPI, Sep 2026", "https://www.knbs.or.ke/wp-content/uploads/2026/09/Kenya-Consumer-Price-Indices-and-Inflation-Rates-September-2026.pdf")
AGRISOKO = ("Agrisoko market prices", "https://www.agrisoko254.com/market-intelligence/county/nairobi")
PESIRA = ("Pesira market prices", "https://www.pesira.io/en/prices")
HUSFARM = ("Husfarm, Nairobi market", "https://husfarm.com/markets/nairobi-market/")
NUMBEO = ("Numbeo, Kenya food prices", "https://www.numbeo.com/food-prices/country_result.jsp?country=Kenya")
AGROMARKET = ("Agromarketday, Nairobi", "http://www.agromarketday.com/markets/16-nairobi")
NO_SOURCE = ("No source found yet", "")


def _food(name, category, kes, unit, kind, source, as_of, note="", piece_kg=None, count_word=""):
    """kes is the price of one `unit` (kg, l or piece). piece_kg is what one piece,
    bunch or finger weighs, for foods priced by weight but bought by count."""
    label, url = source
    return {"name": name, "category": category, "kes": kes, "unit": unit, "kind": kind,
            "source": label, "url": url, "as_of": as_of, "note": note,
            "piece_kg": piece_kg, "count_word": count_word}


FOODS = {
    # Grains & flours
    "maize_flour": _food("Maize flour", "Grains & flours", round(173.25 / 2, 2), "kg", "official", KNBS_NOV, "Nov 2026",
                         "Fortified, KSh 173.25 for 2 kg"),
    "wheat_flour": _food("Wheat flour", "Grains & flours", round(187.22 / 2, 2), "kg", "official", KNBS_NOV, "Nov 2026",
                         "KSh 187.22 for 2 kg"),
    "millet_flour": _food("Millet flour (wimbi)", "Grains & flours", 185, "kg", "estimate",
                          ("Soko pure wimbi flour 1 kg, EdgeXM", "https://www.edgexm.co.ke/store/category/flour/soko-pure-wimbi-1kg/"),
                          "seen Dec 2026",
                          "Retail 1 kg pack. Other sellers: about KSh 145/kg loose (Betta Grains) to KSh 240/kg (Kenya Agri Atlas)"),
    "rice": _food("Rice", "Grains & flours", round(85.63 / 0.4536, 2), "kg", "estimate", NUMBEO, "Dec 2026",
                  "KSh 85.63 per lb, mostly supermarket prices"),
    "bread": _food("Brown bread", "Grains & flours", 170, "kg", "estimate",
                   ("Carrefour Kenya, brown sliced bread", "https://www.carrefour.ke/mafken/en/c/FKEN1610302"), "seen Dec 2026",
                   "KSh 68 for a 400 g loaf; 400 g loaves sell for KSh 56 to 70 (Soko Directory, Jun 2026)",
                   piece_kg=0.025, count_word="slices"),
    "maize_cob": _food("Green maize", "Grains & flours", 26, "piece", "estimate",
                       ("Mybigorder, green maize", "https://mybigorder.com/product/Green-Soft-Maize1Cob-gkQq2"), "seen Dec 2026",
                       "KSh 25.86 a cob. In season about KSh 10 to 20 at the roadside; KSh 59 at Carrefour",
                       count_word="cobs"),
    # Legumes
    "beans": _food("Beans", "Legumes", 190.45, "kg", "official", KNBS_NOV, "Nov 2026", "Up 2.5% on October"),
    "githeri_mix": _food("Githeri mix", "Legumes", round(0.5 * 72.97 + 0.5 * 190.45, 2), "kg", "derived", KNBS_NOV, "Nov 2026",
                         "Half loose maize grain (KSh 72.97/kg), half beans (KSh 190.45/kg)"),
    "ndengu": _food("Ndengu (green grams)", "Legumes", 130, "kg", "estimate", AGRISOKO, "2026",
                    "Nairobi; Pesira lists KSh 164.54/kg"),
    # Vegetables
    "sukuma": _food("Sukuma wiki", "Vegetables", 122.49, "kg", "official", KNBS_SEP, "Sep 2026",
                    "A bunch is taken as 150 g. KNBS says it fell 2.5% in November but gives no new price", piece_kg=0.15, count_word="bunches"),
    "managu": _food("Managu", "Vegetables", 39, "piece", "estimate",
                    ("Zucchini Food Market, managu", "https://zucchini.co.ke/products/managu-african-nightshade-per-bunch"),
                    "seen Dec 2026",
                    "One bunch. Other Nairobi grocers: KSh 45 to 50; much more in a drought", count_word="bunches"),
    "cabbage": _food("Cabbage", "Vegetables", 84.94, "kg", "official", KNBS_NOV, "Nov 2026",
                     "A head is taken as 1.2 kg", piece_kg=1.2, count_word="heads"),
    "tomatoes": _food("Tomatoes", "Vegetables", 110.58, "kg", "official", KNBS_NOV, "Nov 2026", "Up 3.9% on October"),
    "onions": _food("Onions", "Vegetables", 123.37, "kg", "official", KNBS_NOV, "Nov 2026"),
    # Starchy roots and bananas
    "sweet_potatoes": _food("Sweet potatoes", "Starchy roots", 33, "kg", "estimate",
                            ("Agrisoko, sweet potatoes", "https://www.agrisoko254.com/market-intelligence/sweet-potatoes"), "Oct 2026",
                            "Farmgate price; market stalls charge more"),
    "arrowroots": _food("Arrowroots (nduma)", "Starchy roots", 199, "kg", "estimate",
                        ("Zucchini Food Market, nduma", "https://zucchini.co.ke/products/arrowroot-2pcs"), "Dec 2026",
                        "Nairobi retail. About KSh 120/kg from farms (Arrowroots Farming Kenya); KSh 150 to 230 elsewhere"),
    "matoke": _food("Matoke", "Starchy roots", 15, "piece", "estimate",
                    ("World Prices, Nairobi supermarkets", "https://world-prices.com/en/kenya/prices/nairobi/shops"), "2026",
                    "KSh 99/kg, with one finger taken as 150 g. A 12-finger bunch is about KSh 220 online",
                    count_word="fingers"),
    # Protein
    "omena": _food("Omena", "Protein", 507.35, "kg", "estimate", PESIRA, "Aug 2026"),
    "eggs": _food("Eggs", "Protein", round(223.25 / 12, 2), "piece", "estimate", NUMBEO, "Dec 2026",
                  "KSh 223.25 a dozen"),
    # Dairy
    "milk": _food("Milk", "Dairy", round(69.00 * 2, 2), "l", "official", KNBS_NOV, "Nov 2026",
                  "Fresh packet milk, KSh 69 for 500 ml (up 7.6% on October)"),
    # Fruit
    "bananas": _food("Bananas", "Fruit", round(56.45 / 0.4536, 2), "kg", "estimate", NUMBEO, "Dec 2026",
                     "KSh 56.45 per lb; one banana is taken as 120 g", piece_kg=0.12, count_word=""),
    "pawpaw": _food("Pawpaw", "Fruit", 50, "kg", "estimate", HUSFARM, "Oct 2026"),
    "avocado": _food("Avocado", "Fruit", 25, "kg", "estimate", AGROMARKET, "undated",
                     "Looks like a wholesale price; one avocado is taken as 250 g", piece_kg=0.25, count_word=""),
    # Pantry
    "sugar": _food("Sugar", "Pantry", 162.74, "kg", "official", KNBS_NOV, "Nov 2026"),
    "cooking_oil": _food("Cooking oil", "Pantry", 361.04, "l", "official", KNBS_OCT, "Oct 2026",
                         "Not in the November table, so October's price is used"),
    "tea_leaves": _food("Tea leaves", "Pantry", 448, "kg", "estimate",
                        ("Carrefour Kenya, Ketepa Fahari 500 g", "https://www.carrefour.ke/mafken/en/black-loose/fahari-ya-kenya-loose-tea-500g/p/22902"),
                        "seen Dec 2026", "KSh 224 for 500 g; other shops KSh 242 to 255"),
}

SEED_FOODS = dict(FOODS)


def use_foods(foods):
    """Price meals with `foods` (the rows from the database) from now on."""
    global FOODS
    FOODS = foods


# Words in an ingredient line that name a food.
ALIASES = {
    "maize flour": "maize_flour", "millet flour": "millet_flour", "wheat flour": "wheat_flour",
    "rice": "rice", "brown bread": "bread", "bread": "bread", "maize cob": "maize_cob",
    "beans": "beans", "githeri mix": "githeri_mix", "ndengu": "ndengu", "green grams": "ndengu",
    "sukuma wiki": "sukuma", "sukuma": "sukuma", "managu": "managu", "cabbage": "cabbage",
    "tomatoes": "tomatoes", "tomato": "tomatoes", "onions": "onions", "onion": "onions",
    "sweet potatoes": "sweet_potatoes", "arrowroots": "arrowroots", "matoke": "matoke",
    "omena": "omena", "eggs": "eggs", "egg": "eggs", "milk": "milk",
    "bananas": "bananas", "banana": "bananas", "pawpaw": "pawpaw", "avocado": "avocado",
    "sugar": "sugar", "cooking oil": "cooking_oil", "oil": "cooking_oil",
}

# Ingredients that are made from other foods: what one serving uses, in base units.
RECIPES = {
    "tea with milk": [("milk", 0.125), ("tea_leaves", 0.002), ("sugar", 0.005)],
    "tea": [("milk", 0.125), ("tea_leaves", 0.002), ("sugar", 0.005)],
    "black tea": [("tea_leaves", 0.002), ("sugar", 0.005)],
    "chapati": [("wheat_flour", 0.06), ("cooking_oil", 0.005)],
    "onion & tomato": [("tomatoes", 0.1), ("onions", 0.05)],
    "tomato & onion": [("tomatoes", 0.1), ("onions", 0.05)],
}

_LINE = re.compile(r"^(?P<name>.*?)(?:\s+(?P<amount>x\d+|\d+(?:[./]\d+)?)\s*(?P<unit>g|kg|ml|l|tsp|tbsp|bunch(?:es)?|fingers?|slices?|cups?)?)?$", re.I)


def _base_qty(food, amount, unit):
    """How much of `food`, in its own price unit, an amount like ("150", "g") is."""
    unit = (unit or "").lower()
    if amount.startswith("x"):
        n, unit = float(amount[1:]), "piece"
    elif "/" in amount:
        top, bottom = amount.split("/")
        n, unit = float(top) / float(bottom), unit or "piece"
    else:
        n = float(amount)
    if unit in ("g", "ml"):
        n, unit = n / 1000, "kg"
    elif unit == "tsp":
        n, unit = n * 0.005, "kg"
    elif unit == "tbsp":
        n, unit = n * 0.015, "kg"
    elif unit in ("kg", "l"):
        unit = "kg"
    else:
        unit = "piece"  # bunch, finger, slice, x2, 1/4 ...
    if food["unit"] == "piece":
        return n if unit == "piece" else n / (food["piece_kg"] or 1)
    # Priced by weight or volume (kg and l treated alike, which is right for milk).
    return n if unit == "kg" else n * (food["piece_kg"] or 0)


def ingredient_parts(line):
    """[(food key, quantity in its price unit), ...] for one ingredient line,
    e.g. "Maize flour 150g" -> [("maize_flour", 0.15)]. Unknown foods give []."""
    text = line.strip()
    if text.lower() in RECIPES:
        return list(RECIPES[text.lower()])
    m = _LINE.match(text)
    name, amount = m.group("name").strip().lower(), m.group("amount")
    if amount is None:
        return []
    if name in RECIPES:  # "Chapati x2", "Tea with milk 250ml"
        servings = float(amount[1:]) if amount.startswith("x") else 1
        return [(k, q * servings) for k, q in RECIPES[name]]
    key = ALIASES.get(name)
    if not key:
        return []
    return [(key, _base_qty(FOODS[key], amount, m.group("unit")))]


def meal_cost(ingredients):
    """What a meal's ingredients cost, in whole KES."""
    return round(sum(FOODS[k]["kes"] * q for line in ingredients for k, q in ingredient_parts(line)))


def unpriced(ingredients):
    """Ingredient lines no price could be found for (to catch typos and new foods)."""
    return [line for line in ingredients if not ingredient_parts(line)]


def _show_qty(food, qty):
    if food["piece_kg"] or food["unit"] == "piece":  # bought by count, not weighed
        n = math.ceil(qty / food["piece_kg"] - 1e-9) if food["unit"] != "piece" and food["piece_kg"] else math.ceil(qty - 1e-9)
        word = food["count_word"]
        if n == 1:
            word = _SINGULAR.get(word, word)
        return f"{n} {word}".strip()
    if food["unit"] == "l":
        return f"{qty:.1f} L".replace(".0 L", " L") if qty >= 1 else f"{round(qty * 1000, -1):.0f} ml"
    return f"{qty:.1f} kg".replace(".0 kg", " kg") if qty >= 1 else f"{round(qty * 1000, -1):.0f} g"


def shopping_list(days, people=1):
    """Everything a week of meals needs for `people`, one line per food, costed from FOODS."""
    totals = {}
    for d in days:
        for m in d["meals"]:
            for line in m["ingredients"]:
                for k, q in ingredient_parts(line):
                    totals[k] = totals.get(k, 0) + q * people
    order = list(FOODS)
    items = []
    for k in sorted(totals, key=order.index):
        food, qty = FOODS[k], totals[k]
        items.append({"category": food["category"], "item": food["name"], "food": k,
                      "quantity": _show_qty(food, qty), "est_cost_kes": max(1, round(food["kes"] * qty)),
                      "kind": food["kind"]})
    return items


_SINGULAR = {"bunches": "bunch", "heads": "head", "fingers": "finger", "slices": "slice", "cobs": "cob"}


def price_label(food):
    """e.g. "KES 86.63 per kg", "KES 30 per bunch"."""
    unit = {"kg": "kg", "l": "litre"}.get(food["unit"]) or _SINGULAR.get(food["count_word"], "piece")
    return f"KES {food['kes']:,.2f} per {unit}".replace(".00 per", " per")
