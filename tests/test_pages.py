"""Every page opens, and the main forms check what they're given."""
import pytest

import app as nutriai
import db
from conftest import text_of


@pytest.mark.parametrize("path", ["/", "/login", "/register", "/forgot-password", "/prices"])
def test_public_pages_open(client, path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("path", ["/dashboard", "/dashboard?view=meals", "/dashboard?view=budget",
                                  "/dashboard?view=shopping", "/dashboard?view=plans", "/profile", "/plans",
                                  "/plans/new", "/plans/1", "/quick-meal", "/assistant", "/account/password"])
def test_app_pages_open(demo, path):
    assert demo.get(path).status_code == 200


def test_someone_elses_plan_is_not_found(client):
    client.post("/register", data={"name": "Other", "email": "other@example.com",
                                   "password": "longpassword", "confirm_password": "longpassword"})
    assert client.get("/plans/1").status_code == 404  # plan 1 is the demo account's


def test_new_plan_checks_the_form(demo):
    r = demo.post("/plans/new", data={"weekly_budget_kes": "lots", "household_size": "1", "start_date": "2026-12-14"})
    assert r.status_code == 400 and "must be a number" in text_of(r)
    r = demo.post("/plans/new", data={"weekly_budget_kes": "2000", "household_size": "other",
                                      "household_other": "50", "start_date": "2026-12-14"})
    assert r.status_code == 400 and "6 to 30" in text_of(r)


def test_eating_a_meal_counts_its_cost(demo):
    r = demo.post("/plans/1/eaten", data={"day": 0, "meal": "Lunch"}, follow_redirects=True)
    assert "taken off your budget" in text_of(r)
    r = demo.post("/plans/1/eaten", data={"day": 0, "meal": "Lunch"}, follow_redirects=True)
    assert "Undone" in text_of(r)


def test_profile_saves(demo):
    r = demo.post("/profile", data={"age": 35, "sex": "male", "weight_kg": 70, "height_cm": 175,
                                    "activity_level": "light", "weekly_budget_kes": 1500,
                                    "allergies": ["Fish"], "preferred_staples": ["Rice"]}, follow_redirects=True)
    assert "Profile saved." in text_of(r)
    with nutriai.app.app_context():
        saved = db.get_profile(1)
    assert (saved["age"], saved["sex"], saved["allergies"], saved["weekly_budget_kes"]) == (35, "male", ["Fish"], 1500)
