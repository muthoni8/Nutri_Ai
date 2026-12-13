"""Sign up, log in, emails, forgotten and changed passwords."""
import re

import app as nutriai
from conftest import DEMO, text_of


def reset_link(email):
    return re.search(r"http://localhost(/reset-password/\S+)", email["text"]).group(1)


def verify_link(email):
    return re.search(r"http://localhost(/verify-email/\S+)", email["text"]).group(1)


def sign_up(client, email="achieng@example.com", name="Achieng Otieno"):
    return client.post("/register", data={"name": name, "email": email,
                                          "password": "longpassword", "confirm_password": "longpassword"})


def test_sign_up_asks_to_confirm_the_email(client, outbox):
    r = sign_up(client)
    assert r.status_code == 302 and r.headers["Location"] == "/verify-email"
    assert [m["subject"] for m in outbox] == ["Confirm your email for NutriAI"]
    assert outbox[0]["to"] == "achieng@example.com" and "Hi Achieng" in outbox[0]["text"]
    assert "achieng@example.com" in text_of(client.get("/verify-email"))
    for path in ("/profile", "/dashboard", "/plans/new"):  # nothing else until it's confirmed
        r = client.get(path)
        assert r.status_code == 302 and r.headers["Location"] == "/verify-email", path
    r = client.get(verify_link(outbox[0]))
    assert r.status_code == 302 and r.headers["Location"] == "/profile"
    assert client.get("/profile").status_code == 200
    assert client.get("/verify-email").headers["Location"] == "/dashboard"


def test_an_unconfirmed_account_logs_in_to_the_reminder_without_an_alert(client, outbox):
    sign_up(client)
    client.get("/logout")
    r = client.post("/login", data={"email": "achieng@example.com", "password": "longpassword"})
    assert r.status_code == 302 and r.headers["Location"] == "/verify-email"
    assert [m["subject"] for m in outbox] == ["Confirm your email for NutriAI"]  # no log-in alert


def test_a_link_opened_on_another_device_confirms_then_asks_to_log_in(client, outbox):
    sign_up(client)
    phone = nutriai.app.test_client()
    r = phone.get(verify_link(outbox[0]), follow_redirects=True)
    assert "Email confirmed. Log in" in text_of(r)
    assert phone.get("/profile").status_code == 302  # the link alone doesn't log anyone in
    assert client.get("/profile").status_code == 200  # the device that signed up can carry on


def test_broken_or_expired_confirmation_links_are_refused(client, outbox, monkeypatch):
    sign_up(client)
    link = verify_link(outbox[0])
    assert "expired" in text_of(client.get(link[:-3] + "abc", follow_redirects=True))
    monkeypatch.setattr(nutriai, "VERIFY_MAX_AGE_S", -1)  # as if a day had passed
    assert "expired" in text_of(client.get(link, follow_redirects=True))
    assert client.get("/profile").status_code == 302


def test_sending_again_waits_a_minute(client, outbox, monkeypatch):
    sign_up(client)
    r = client.post("/verify-email/resend", follow_redirects=True)
    assert "You can ask again in" in text_of(r) and len(outbox) == 1
    monkeypatch.setattr(nutriai, "RESEND_WAIT_S", 0)
    r = client.post("/verify-email/resend", follow_redirects=True)
    assert "sent a new link" in text_of(r) and len(outbox) == 2


def test_a_mistyped_address_can_be_changed_and_the_old_link_stops_working(client, outbox):
    sign_up(client, "achieng@exmaple.com")
    old = verify_link(outbox[0])
    r = client.post("/verify-email/change", data={"email": DEMO["email"]}, follow_redirects=True)
    assert "already an account" in text_of(r)
    client.post("/verify-email/change", data={"email": "achieng@example.com"})
    assert outbox[-1]["to"] == "achieng@example.com"
    assert "expired" in text_of(client.get(old, follow_redirects=True))
    assert client.get(verify_link(outbox[-1])).headers["Location"] == "/profile"


def test_a_password_reset_also_confirms_the_email(client, outbox):
    sign_up(client)
    client.get("/logout")
    client.post("/forgot-password", data={"email": "achieng@example.com"})
    client.post(reset_link(outbox[-1]), data={"password": "brand-new-pass", "confirm_password": "brand-new-pass"})
    assert client.get("/profile").status_code == 200


def test_accounts_from_before_confirmation_existed_count_as_confirmed():
    import db
    with nutriai.app.app_context():
        conn = db.get_db()
        conn.execute("ALTER TABLE users DROP COLUMN email_verified")
        conn.execute("INSERT INTO users (name, email, password_hash) VALUES ('Old', 'old@example.com', 'x')")
        db.setup()
        row = conn.execute("SELECT email_verified FROM users WHERE email = 'old@example.com'").fetchone()
        assert row["email_verified"] == 1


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
    sign_up(client, "trizah@example.com", "Trizah")
    client.post("/forgot-password", data={"email": "trizah@example.com"})
    assert "https://nutriai.example.org/verify-email/" in outbox[0]["text"]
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



# --------------------------------------------------------------------------- too many wrong passwords
def wrong(client, email=None, ip="10.0.0.1"):
    return client.post("/login", data={"email": email or DEMO["email"], "password": "wrong-password"},
                       environ_base={"REMOTE_ADDR": ip})


def test_five_wrong_passwords_make_that_email_wait(client, monkeypatch):
    for _ in range(5):
        assert wrong(client).status_code == 400
    r = client.post("/login", data=DEMO, environ_base={"REMOTE_ADDR": "10.0.0.1"})
    assert r.status_code == 429 and "Wait 15 minutes" in text_of(r)  # even the right password waits
    assert wrong(client, ip="10.0.0.2").status_code == 429  # from anywhere: it's the email that waits
    assert client.post("/login", data={**DEMO, "email": DEMO["email"].upper()}).status_code == 429
    later = nutriai.time.time() + 15 * 60 + 1
    monkeypatch.setattr("db.time.time", lambda: later)
    assert client.post("/login", data=DEMO).status_code == 302


def test_a_right_password_clears_the_count(client):
    for _ in range(4):
        wrong(client)
    assert client.post("/login", data=DEMO).status_code == 302
    client.get("/logout")
    for _ in range(4):
        assert wrong(client).status_code == 400  # the count started again


def test_one_address_guessing_many_emails_must_wait(client):
    for n in range(30):
        assert wrong(client, email=f"person{n}@example.com").status_code == 400
    assert wrong(client, email="someone-new@example.com").status_code == 429
    assert wrong(client, email="someone-new@example.com", ip="10.0.0.9").status_code == 400


def test_a_password_reset_ends_the_wait(client, outbox):
    for _ in range(5):
        wrong(client)
    client.post("/forgot-password", data={"email": DEMO["email"]})
    link = reset_link(outbox[-1])
    client.post(link, data={"password": "brand-new-pass", "confirm_password": "brand-new-pass"})
    client.get("/logout")
    assert client.post("/login", data={**DEMO, "password": "brand-new-pass"}).status_code == 302


# --------------------------------------------------------------------------- the demo account online
def test_online_the_demo_account_is_not_created_and_cannot_log_in(client, monkeypatch, tmp_path):
    import db
    monkeypatch.setenv("NUTRIAI_HTTPS", "1")
    assert client.post("/login", data=DEMO).status_code == 400  # an old database that has it: refused
    nutriai.app.config["DATABASE"] = str(tmp_path / "online.db")
    with nutriai.app.app_context():
        db.setup()
        assert db.user_by_email(DEMO["email"]) is None  # a new database online: never made
    monkeypatch.setenv("NUTRIAI_DEMO", "1")  # unless asked for
    with nutriai.app.app_context():
        assert db.demo_allowed()


def test_remove_demo_deletes_the_account():
    runner = nutriai.app.test_cli_runner()
    assert "Demo account deleted" in runner.invoke(args=["remove-demo"]).output
    assert "no demo account" in runner.invoke(args=["remove-demo"]).output


# --------------------------------------------------------------------------- https online
def test_online_http_pages_move_to_https(client, monkeypatch):
    monkeypatch.setenv("NUTRIAI_HTTPS", "1")
    monkeypatch.setenv("NUTRIAI_BEHIND_PROXY", "1")
    monkeypatch.setenv("NUTRIAI_PUBLIC_URL", "https://nutriai.example.org")
    r = client.get("/login?next=/plans", headers={"Host": "evil.example.com"})
    assert r.status_code == 308 and r.headers["Location"] == "https://nutriai.example.org/login?next=/plans"
    monkeypatch.delenv("NUTRIAI_BEHIND_PROXY")
    assert client.get("/login").status_code == 200  # on your own computer: never redirected
