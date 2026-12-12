"""Sign up, log in, emails, forgotten and changed passwords."""
import re

import app as nutriai
from conftest import DEMO, text_of


def reset_link(email):
    return re.search(r"http://localhost(/reset-password/\S+)", email["text"]).group(1)


def test_sign_up_logs_in_and_sends_a_welcome(client, outbox):
    r = client.post("/register", data={"name": "Achieng Otieno", "email": "achieng@example.com",
                                       "password": "longpassword", "confirm_password": "longpassword"})
    assert r.status_code == 302 and r.headers["Location"] == "/profile"
    assert [m["subject"] for m in outbox] == ["Welcome to NutriAI"]
    assert outbox[0]["to"] == "achieng@example.com" and "Hi Achieng" in outbox[0]["text"]
    assert client.get("/profile").status_code == 200  # logged in


def test_sign_up_without_mail_settings_still_works(client):
    r = client.post("/register", data={"name": "Juma", "email": "juma@example.com",
                                       "password": "longpassword", "confirm_password": "longpassword"},
                    follow_redirects=True)
    assert r.status_code == 200
    assert "welcome email" not in text_of(r)  # it doesn't claim one was sent


def test_sign_up_checks_the_form(client, outbox):
    r = client.post("/register", data={"name": "A", "email": "a@example.com",
                                       "password": "short", "confirm_password": "different"})
    assert r.status_code == 400
    page = text_of(r)
    assert "at least 8 characters" in page and "do not match" in page
    assert outbox == []
    client.post("/register", data={"name": "A", "email": "dup@example.com",
                                   "password": "longpassword", "confirm_password": "longpassword"})
    r = client.post("/register", data={"name": "B", "email": "DUP@example.com",
                                       "password": "longpassword", "confirm_password": "longpassword"})
    assert r.status_code == 400 and "already an account" in text_of(r)


def test_log_in_sends_an_alert_with_a_reset_link(client, outbox):
    r = client.post("/login", data=DEMO, headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/131.0"},
                    environ_base={"REMOTE_ADDR": "41.90.12.34"})
    assert r.status_code == 302
    alert = outbox[-1]
    assert alert["subject"] == "New log-in to your NutriAI account"
    assert "Chrome on Android" in alert["text"] and "41.90.12.34" in alert["text"]
    assert "/forgot-password" in alert["text"]


def test_wrong_password_sends_nothing(client, outbox):
    r = client.post("/login", data={**DEMO, "password": "wrong-password"})
    assert r.status_code == 400 and "don't match" in text_of(r)
    assert outbox == []


def test_forgot_password_answers_the_same_for_unknown_emails(client, outbox):
    known = text_of(client.post("/forgot-password", data={"email": DEMO["email"]}, follow_redirects=True))
    unknown = text_of(client.post("/forgot-password", data={"email": "nobody@example.com"}, follow_redirects=True))
    assert "we've sent it a link" in known and "we've sent it a link" in unknown
    assert [m["to"] for m in outbox] == [DEMO["email"]]  # only a real account gets an email


def test_reset_link_sets_a_new_password_once(client, outbox):
    client.post("/forgot-password", data={"email": DEMO["email"]})
    link = reset_link(outbox[-1])
    assert client.get(link).status_code == 200
    r = client.post(link, data={"password": "brand-new-pass", "confirm_password": "brand-new-pass"})
    assert r.status_code == 302
    assert outbox[-1]["subject"] == "Your NutriAI password was changed"
    client.get("/logout")
    assert client.post("/login", data=DEMO).status_code == 400  # old password no longer works
    assert client.post("/login", data={**DEMO, "password": "brand-new-pass"}).status_code == 302
    client.get("/logout")
    r = client.get(link, follow_redirects=True)  # the same link can't be used again
    assert "expired or has already been used" in text_of(r)


def test_reset_link_checks_the_new_password(client, outbox):
    client.post("/forgot-password", data={"email": DEMO["email"]})
    r = client.post(reset_link(outbox[-1]), data={"password": "short", "confirm_password": "short"})
    assert r.status_code == 400 and "at least 8 characters" in text_of(r)


def test_expired_or_broken_reset_links_are_refused(client, outbox, monkeypatch):
    client.post("/forgot-password", data={"email": DEMO["email"]})
    link = reset_link(outbox[-1])
    monkeypatch.setattr(nutriai, "RESET_MAX_AGE_S", -1)  # as if an hour had passed
    assert "expired" in text_of(client.get(link, follow_redirects=True))
    monkeypatch.undo()
    assert "expired" in text_of(client.get(link[:-3] + "abc", follow_redirects=True))


def test_change_password(demo, outbox):
    r = demo.post("/account/password", data={"current_password": "wrong", "password": "another-pass",
                                              "confirm_password": "another-pass"})
    assert r.status_code == 400 and "current password isn't right" in text_of(r)
    r = demo.post("/account/password", data={"current_password": DEMO["password"], "password": "another-pass",
                                              "confirm_password": "another-pass"})
    assert r.status_code == 302
    assert demo.get("/profile").status_code == 200  # this device stays logged in
    assert outbox[-1]["subject"] == "Your NutriAI password was changed"


def test_changing_the_password_logs_out_other_devices(client, outbox):
    phone = nutriai.app.test_client()
    assert phone.post("/login", data=DEMO).status_code == 302
    assert client.post("/login", data=DEMO).status_code == 302
    client.post("/account/password", data={"current_password": DEMO["password"], "password": "another-pass",
                                           "confirm_password": "another-pass"})
    r = phone.get("/profile")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert client.get("/profile").status_code == 200


def test_email_links_use_the_public_address(client, outbox, monkeypatch):
    monkeypatch.setenv("NUTRIAI_PUBLIC_URL", "https://nutriai.example.org/")
    client.post("/register", data={"name": "Trizah", "email": "trizah@example.com",
                                   "password": "longpassword", "confirm_password": "longpassword"})
    client.post("/forgot-password", data={"email": "trizah@example.com"})
    assert "https://nutriai.example.org/profile" in outbox[0]["text"]
    assert "https://nutriai.example.org/reset-password/" in outbox[1]["text"]


def test_pages_need_a_log_in(client):
    for path in ("/dashboard", "/profile", "/plans", "/plans/new", "/quick-meal", "/assistant", "/account/password"):
        r = client.get(path)
        assert r.status_code == 302 and "/login" in r.headers["Location"], path


def test_mail_send_now_sends_without_a_thread(monkeypatch):
    import mailer
    delivered = []
    monkeypatch.setattr(mailer, "deliver", delivered.append)
    for name, value in [("MAIL_USERNAME", "sender@gmail.com"), ("MAIL_PASSWORD", "abcdefghijklmnop"),
                        ("MAIL_SEND_NOW", "1")]:
        monkeypatch.setenv(name, value)
    assert mailer.send("a@example.com", "Hi", "text", "<p>html</p>") is None
    assert [m["To"] for m in delivered] == ["a@example.com"]
