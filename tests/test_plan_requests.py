"""Making a plan when the phone's connection drops: the new-plan page sends the form with
a request id and, if the answer never arrives, asks /plans/requests/<id> until it's ready."""
import sqlite3
import time

import pytest

import app as nutriai
import db
from conftest import DEMO, text_of

FORM = {"weekly_budget_kes": 2100, "household_size": "1", "start_date": "2026-12-14"}
SCRIPT = {"X-Requested-With": "fetch"}
RID = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6"


def plan_count():
    return sqlite3.connect(nutriai.app.config["DATABASE"]).execute("SELECT COUNT(*) FROM plans").fetchone()[0]


def logged_in_demo():
    other = nutriai.app.test_client()
    assert other.post("/login", data=DEMO).status_code == 302
    return other


def test_the_script_gets_the_plan_address_back(demo):
    r = demo.post("/plans/new", data={**FORM, "request_id": RID}, headers=SCRIPT)
    assert r.status_code == 200 and r.json["state"] == "done"
    assert "is ready" in text_of(demo.get(r.json["url"]))
    assert demo.get(f"/plans/requests/{RID}").json == {"state": "done", "url": r.json["url"]}


def test_if_the_answer_is_lost_the_status_check_finds_the_plan_and_its_message(demo):
    demo.post("/plans/new", data={**FORM, "request_id": RID}, headers=SCRIPT)
    phone = logged_in_demo()  # a session that never saw the answer to the form
    answer = phone.get(f"/plans/requests/{RID}").json
    assert answer["state"] == "done"
    assert "is ready" in text_of(phone.get(answer["url"]))
    phone.get(f"/plans/requests/{RID}")  # asking again doesn't repeat the message
    assert "is ready" not in text_of(phone.get("/dashboard"))


def test_sending_the_same_form_again_makes_no_second_plan(demo):
    before = plan_count()
    first = demo.post("/plans/new", data={**FORM, "request_id": RID}, headers=SCRIPT).json
    again = demo.post("/plans/new", data={**FORM, "request_id": RID}, headers=SCRIPT).json
    assert first["url"] == again["url"] and plan_count() == before + 1
    r = demo.post("/plans/new", data={**FORM, "request_id": RID})  # the same, sent without the script
    assert r.status_code == 302 and r.headers["Location"] == first["url"] and plan_count() == before + 1


def test_unknown_or_someone_elses_requests_are_unknown(demo, client):
    assert demo.get(f"/plans/requests/{RID}").json == {"state": "unknown"}
    assert demo.get("/plans/requests/short").json == {"state": "unknown"}
    demo.post("/plans/new", data={**FORM, "request_id": RID}, headers=SCRIPT)
    client.post("/register", data={"name": "Other", "email": "other@example.com",
                                   "password": "longpassword", "confirm_password": "longpassword"})
    assert client.get(f"/plans/requests/{RID}").json == {"state": "unknown"}


def test_a_plan_still_being_made_says_so_until_it_is_too_old(demo):
    with nutriai.app.app_context():
        db.start_plan_request(RID, 1)
    assert demo.get(f"/plans/requests/{RID}").json == {"state": "working"}
    with nutriai.app.app_context():
        db.get_db().execute("UPDATE plan_requests SET started_s = ?", (time.time() - 10 * 60,))
        db.get_db().commit()
    assert demo.get(f"/plans/requests/{RID}").json == {"state": "failed"}


def test_form_mistakes_send_the_script_back_to_the_normal_form(demo):
    r = demo.post("/plans/new", data={**FORM, "weekly_budget_kes": "lots", "request_id": RID}, headers=SCRIPT)
    assert r.status_code == 400 and r.json == {"state": "invalid"}
    assert demo.get(f"/plans/requests/{RID}").json == {"state": "unknown"}  # nothing was started


def test_a_plan_that_crashes_is_reported_as_failed(demo, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("disk full")
    monkeypatch.setattr(db, "create_plan", broken)
    with pytest.raises(RuntimeError):
        demo.post("/plans/new", data={**FORM, "request_id": RID}, headers=SCRIPT)
    assert demo.get(f"/plans/requests/{RID}").json == {"state": "failed"}


def test_without_the_script_the_form_still_works_as_before(demo):
    r = demo.post("/plans/new", data=FORM)
    assert r.status_code == 302 and "/plans/" in r.headers["Location"]


# --------------------------------------------------------------------------- changing a plan
CHANGE = {"reply": "Swapped Tuesday's supper.", "changes": [
    {"day": 1, "type": "Supper", "name": "Bean stew", "ingredients": [{"food": "beans", "amount": 100}],
     "calories": 500, "protein_g": 30, "carbs_g": 60, "fat_g": 5}]}


def latest_plan(demo):
    demo.post("/plans/new", data=FORM)
    return sqlite3.connect(nutriai.app.config["DATABASE"]).execute("SELECT MAX(id) FROM plans").fetchone()[0]


def test_a_change_sent_by_the_script_comes_back_to_the_same_plan(demo, gemini):
    plan_id = latest_plan(demo)
    gemini.reply(CHANGE)
    r = demo.post(f"/plans/{plan_id}/revise", data={"request": "more beans", "request_id": RID}, headers=SCRIPT)
    assert r.json == {"state": "done", "url": f"/plans/{plan_id}#change-plan"}
    page = text_of(demo.get(f"/plans/{plan_id}"))
    assert "Your plan has been updated" in page and "Swapped Tuesday's supper." in page


def test_a_lost_change_is_found_by_the_status_check(demo, gemini):
    plan_id = latest_plan(demo)
    gemini.reply(CHANGE)
    demo.post(f"/plans/{plan_id}/revise", data={"request": "more beans", "request_id": RID}, headers=SCRIPT)
    phone = logged_in_demo()
    answer = phone.get(f"/plans/requests/{RID}").json
    assert answer == {"state": "done", "url": f"/plans/{plan_id}#change-plan"}
    assert "Your plan has been updated" in text_of(phone.get(f"/plans/{plan_id}"))


def test_sending_the_same_change_again_asks_gemini_only_once(demo, gemini):
    plan_id = latest_plan(demo)
    gemini.reply(CHANGE)  # only one answer queued: a second call would fail
    asked = len(gemini.prompts)
    form = {"request": "more beans", "request_id": RID}
    first = demo.post(f"/plans/{plan_id}/revise", data=form, headers=SCRIPT).json
    again = demo.post(f"/plans/{plan_id}/revise", data=form, headers=SCRIPT).json
    assert first == again and first["state"] == "done"
    assert len(gemini.prompts) == asked + 1


def test_an_empty_change_sends_the_script_back_to_the_normal_form(demo):
    plan_id = latest_plan(demo)
    r = demo.post(f"/plans/{plan_id}/revise", data={"request": "  ", "request_id": RID}, headers=SCRIPT)
    assert r.status_code == 400 and r.json == {"state": "invalid"}
    assert demo.get(f"/plans/requests/{RID}").json == {"state": "unknown"}
