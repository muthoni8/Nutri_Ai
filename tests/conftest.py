"""Shared test setup.

Every test gets its own temporary database (with the demo account), CSRF checks off,
and no outside services: settings from .env are ignored, Gemini is replaced by a
fake that answers what a test tells it to, and emails are collected in `outbox`
instead of being sent. So the tests never touch instance/nutriai.db, never use
the Gemini quota and never send mail.
"""
import os
import tempfile

# Before the app is imported: it opens its database and secret key at import time.
_TMP = tempfile.mkdtemp(prefix="nutriai-tests-")
os.environ["NUTRIAI_DATABASE"] = os.path.join(_TMP, "import.db")
os.environ["NUTRIAI_SECRET_KEY"] = "test-secret-key-not-for-real-use"

import pytest  # noqa: E402

import ai  # noqa: E402
import app as nutriai  # noqa: E402
import db  # noqa: E402
import mailer  # noqa: E402
import settings  # noqa: E402

DEMO = {"email": db.DEMO_EMAIL, "password": db.DEMO_PASSWORD}


class FakeGemini:
    """Stands in for ai.call_gemini. Queue answers with .reply(...); each call takes
    the next one (a dict for JSON calls, a str for text, an Exception to raise).
    With nothing queued it raises, like Gemini being unreachable."""

    def __init__(self):
        self.answers, self.prompts = [], []

    def reply(self, *answers):
        self.answers.extend(answers)

    def __call__(self, prompt, schema=None, temperature=0.9):
        self.prompts.append(prompt)
        if not self.answers:
            raise RuntimeError("no fake Gemini answer queued")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """Fresh database, no .env, fake Gemini, collected emails: for every test."""
    monkeypatch.setattr(settings, "dotenv", lambda: {})
    for name in ("GEMINI_API_KEY", "GEMINI_MODEL", "MAIL_USERNAME", "MAIL_PASSWORD", "MAIL_SEND_NOW",
                 "NUTRIAI_PUBLIC_URL", "NUTRIAI_HTTPS", "NUTRIAI_DEMO",
                 "NUTRIAI_BEHIND_PROXY"):
        monkeypatch.delenv(name, raising=False)
    nutriai.app.config.update(DATABASE=str(tmp_path / "test.db"), WTF_CSRF_ENABLED=False, TESTING=True)
    with nutriai.app.app_context():
        db.setup()


@pytest.fixture
def gemini(monkeypatch):
    """A fake Gemini that the app believes is switched on."""
    fake = FakeGemini()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(ai, "call_gemini", fake)
    return fake


@pytest.fixture
def outbox(monkeypatch):
    """Emails the app would send, as dicts (to, subject, text, html), with mail switched on."""
    sent = []
    monkeypatch.setenv("MAIL_USERNAME", "sender@gmail.com")
    monkeypatch.setenv("MAIL_PASSWORD", "abcdefghijklmnop")
    monkeypatch.setattr(mailer, "send", lambda to, subject, text, html_body:
                        sent.append({"to": to, "subject": subject, "text": text, "html": html_body}))
    return sent


@pytest.fixture
def client():
    return nutriai.app.test_client()


@pytest.fixture
def demo(client):
    """A client logged in as the demo account (it has a profile and a plan)."""
    r = client.post("/login", data=DEMO)
    assert r.status_code == 302
    return client


def text_of(response):
    """A page's text with tags removed and spaces squeezed, for simple `in` checks."""
    import html
    import re
    body = response.get_data(as_text=True)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body)))


def week_from_gemini(foods=("maize_flour", "beans", "sukuma"), skip=(), extra=None):
    """A Gemini-shaped week: 28 meals built from `foods`. Meals named in `skip`
    ((day, type) pairs, days from 1) are left out; `extra` replaces fields of every meal."""
    meals = []
    for day in range(1, 8):
        for typ in ai.MEAL_ORDER:
            if (day, typ) in skip:
                continue
            meals.append({"day": day, "type": typ, "name": f"{typ} {day}",
                          "ingredients": [{"food": f, "amount": 80} for f in foods],
                          "calories": 500, "protein_g": 25, "carbs_g": 70, "fat_g": 12, **(extra or {})})
    return {"summary": "A week made for you.", "meals": meals}
