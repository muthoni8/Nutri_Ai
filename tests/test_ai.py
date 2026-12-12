"""Everything that asks Gemini, with a fake Gemini: plans, changes, quick meals, answers."""
import re
import sqlite3

import ai
import app as nutriai
from conftest import text_of, week_from_gemini

QUOTA = Exception("429 RESOURCE_EXHAUSTED. {'error': {'message': 'Quota exceeded. Please retry in 6h56m53.07s.'}}")


def new_plan(client, budget=2100, people="1"):
    r = client.post("/plans/new", data={"weekly_budget_kes": budget, "household_size": people,
                                        "start_date": "2026-12-14"})
    assert r.status_code == 302, text_of(r)
    return int(r.headers["Location"].rsplit("/", 1)[1])


def slots(plan_id):
    con = sqlite3.connect(nutriai.app.config["DATABASE"])
    return {(d, t): n for d, t, n in con.execute(
        "SELECT day_idx, meal_type, meal_name FROM plan_meals WHERE plan_id = ?", (plan_id,))}


# --------------------------------------------------------------------------- weekly plans
def test_a_plan_uses_geminis_week_and_note(demo, gemini):
    gemini.reply(week_from_gemini())
    plan_id = new_plan(demo)
    assert set(slots(plan_id).values()) <= {f"{t} {d}" for d in range(1, 8) for t in ai.MEAL_ORDER}
    page = text_of(demo.get(f"/plans/{plan_id}"))
    assert "A week made for you." in page
    assert "Wanjiku" in gemini.prompts[0] and "Peanuts" in gemini.prompts[0]  # the profile is in the prompt


def test_unsafe_or_unknown_meals_from_gemini_are_dropped(demo, gemini):
    week = week_from_gemini()
    week["meals"][0]["ingredients"].append({"food": "omena", "amount": 50})       # fine for this profile
    week["meals"][1]["name"] = "Peanut stew"                                       # demo is allergic to peanuts
    week["meals"][2]["ingredients"] = [{"food": "caviar", "amount": 50}]           # not on the price list
    week["meals"][3]["ingredients"] = [{"food": "beans", "amount": 5000}]          # a silly amount
    meals_, slots_, dropped = ai.clean_meals(week, ["Peanuts"], ai.ingredient_codes())
    assert dropped == 3 and len(slots_) == 25
    assert "Peanut stew" not in slots_.values()


def test_without_gemini_the_plan_uses_built_in_meals(demo):
    plan_id = new_plan(demo)
    assert len(slots(plan_id)) == 28


def test_a_used_up_quota_is_explained_and_built_in_meals_are_used(demo, gemini):
    gemini.reply(QUOTA)
    r = demo.post("/plans/new", data={"weekly_budget_kes": 2100, "household_size": "1",
                                      "start_date": "2026-12-14"}, follow_redirects=True)
    page = text_of(r)
    assert "used up its allowance" in page and "about 7 hours" in page and "standard meals" in page


def test_any_budget_is_accepted_and_a_shortfall_is_shown(demo, gemini):
    gemini.reply(week_from_gemini(foods=("maize_flour",), extra={"calories": 300, "protein_g": 5}))
    plan_id = new_plan(demo, budget=150)
    assert "Money is very tight" in gemini.prompts[0]
    page = text_of(demo.get(f"/plans/{plan_id}"))
    assert "This week falls short of what you need" in page


# --------------------------------------------------------------------------- changing a plan in words
def test_a_change_replaces_only_the_meals_asked_for(demo, gemini):
    plan_id = new_plan(demo)
    before = slots(plan_id)
    demo.post(f"/plans/{plan_id}/eaten", data={"day": 0, "meal": "Supper"})
    gemini.reply({"reply": "Swapped two suppers.", "changes": [
        {"day": 1, "type": "Supper", "name": "Eaten already", "ingredients": [{"food": "beans", "amount": 100}],
         "calories": 500, "protein_g": 30, "carbs_g": 60, "fat_g": 5},          # day 1 supper is eaten: refused
        {"day": 2, "type": "Supper", "name": "Bean stew", "ingredients": [{"food": "beans", "amount": 100}],
         "calories": 500, "protein_g": 30, "carbs_g": 60, "fat_g": 5},
    ]})
    r = demo.post(f"/plans/{plan_id}/revise", data={"request": "more beans please"}, follow_redirects=True)
    after = slots(plan_id)
    assert after[(0, "Supper")] == before[(0, "Supper")]
    assert after[(1, "Supper")] == "Bean stew"
    page = text_of(r)
    assert "Swapped two suppers." in page and "more beans please" in page
    assert "[eaten]" in gemini.prompts[-1]  # prompts[0] was the (failed) new-plan request


def test_a_change_that_breaks_an_allergy_changes_nothing(demo, gemini):
    plan_id = new_plan(demo)
    before = slots(plan_id)
    gemini.reply({"reply": "Added peanuts.", "changes": [
        {"day": 1, "type": "Breakfast", "name": "Peanut porridge", "ingredients": [{"food": "millet_flour", "amount": 70}],
         "calories": 400, "protein_g": 12, "carbs_g": 70, "fat_g": 8}]})
    r = demo.post(f"/plans/{plan_id}/revise", data={"request": "add peanuts"}, follow_redirects=True)
    assert slots(plan_id) == before
    assert "left out because it broke your allergies" in text_of(r)


# --------------------------------------------------------------------------- quick meal
def quick(food="beans", have=False, name="Bean stew"):
    return {"name": name, "type": "Supper", "ingredients": [{"food": food, "amount": 100, "have": have},
                                                            {"food": "maize_flour", "amount": 150, "have": True}],
            "extras": ["salt"], "steps": ["Boil the beans.", "Make ugali."],
            "calories": 650, "protein_g": 25, "carbs_g": 110, "fat_g": 6, "note": "Filling and cheap."}


def test_quick_meal_prices_only_what_to_buy(demo, gemini):
    gemini.reply(quick())
    r = demo.post("/quick-meal", data={"budget_kes": 300, "people": 2, "meal_type": "Supper", "have": "maize flour"})
    page = text_of(r)
    assert r.status_code == 200 and "Bean stew" in page and "From your kitchen" in page
    assert re.search(r"KES \d+ to buy, within your KES 300", page)
    assert "Make ugali." in page


def test_quick_meal_asks_again_when_the_first_is_unsafe(demo, gemini):
    gemini.reply(quick(name="Peanut stew"), quick(name="Bean stew"))
    page = text_of(demo.post("/quick-meal", data={"budget_kes": 300, "people": 1, "meal_type": ""}))
    assert "Bean stew" in page and "Peanut stew" not in page
    assert "was rejected" in gemini.prompts[1]


def test_quick_meal_never_shows_an_unsafe_meal(demo, gemini):
    gemini.reply(quick(name="Peanut stew"), quick(name="Peanut soup"))
    r = demo.post("/quick-meal", data={"budget_kes": 300, "people": 1})
    assert r.status_code == 400 and "Peanut" not in text_of(r).split("Quick meal", 2)[-1].split("How it works")[0]


# --------------------------------------------------------------------------- questions
def test_asking_about_a_meal_keeps_the_answer_under_it(demo, gemini):
    plan_id = new_plan(demo)
    gemini.reply("**Boil** it.\n\n* Then serve.")
    r = demo.post(f"/plans/{plan_id}/ask", data={"day": 0, "meal": "Lunch", "question": "How do I cook it?"})
    assert r.status_code == 302 and "asked=0:Lunch" in r.headers["Location"]
    page = demo.get(r.headers["Location"]).get_data(as_text=True)
    assert "Boil it." in page and "- Then serve." in page and "**" not in page  # markdown made plain


def test_the_assistant_knows_the_plan_and_the_conversation(demo, gemini):
    new_plan(demo)
    gemini.reply("Ugali and sukuma.", "Yes, add beans.")
    demo.post("/assistant", data={"question": "What can I cook tonight?"})
    demo.post("/assistant", data={"question": "Can I add protein?"})
    page = text_of(demo.get("/assistant"))
    assert "Ugali and sukuma." in page and "Yes, add beans." in page
    asked, followed_up = gemini.prompts[-2:]  # before them: the (failed) new-plan request
    assert "runs from Monday 14 December" in asked
    assert "What can I cook tonight?" in followed_up  # the earlier message is passed on
    demo.post("/assistant/clear")
    assert "Ugali and sukuma." not in text_of(demo.get("/assistant"))


def test_the_assistant_explains_a_used_up_quota(demo, gemini):
    gemini.reply(QUOTA)
    page = text_of(demo.post("/assistant", data={"question": "hello"}))
    assert "used up its allowance" in page and "about 7 hours" in page


def test_without_a_key_the_assistant_says_so(demo):
    page = text_of(demo.post("/assistant", data={"question": "hello"}))
    assert "isn't switched on" in page
