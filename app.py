"""NutriAI - Flask entry point.

Accounts, profiles, plans, meals eaten and food prices are stored in SQLite
(see db.py). Each week is planned by Gemini around the person (ai.py), or from
the built-in meals in meals.py without it, and kept within the plan's budget.
"""
import os
import random
import re
import secrets
import smtplib
import sqlite3
import time
from datetime import date, datetime
from functools import wraps
from urllib.parse import urlsplit

import click
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from flask_wtf.csrf import CSRFError, CSRFProtect
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash

import ai
import db
import mailer
import meals
import prices
from nutrition import daily_targets
from settings import setting

app = Flask(__name__)
mailer.log = app.logger  # so emails sent (or not) show up in the app's log


def load_secret_key():
    """The key that signs log-in sessions and form tokens.

    Uses NUTRIAI_SECRET_KEY if it is set (do that on a server). Otherwise the key
    is made once at random and kept in instance/secret_key, which git ignores,
    so it is never the same as anyone else's and never ends up on GitHub.
    """
    key = setting("NUTRIAI_SECRET_KEY")
    if key:
        return key
    path = os.path.join(app.instance_path, "secret_key")
    key = open(path).read().strip() if os.path.exists(path) else ""
    if len(key) < 32:  # missing, or left empty by an interrupted start
        os.makedirs(app.instance_path, exist_ok=True)
        key = secrets.token_hex(32)
        with open(path, "w") as f:
            f.write(key)
    return key


app.config["SECRET_KEY"] = load_secret_key()
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Online, behind HTTPS (see "Putting it online" in the README):
if setting("NUTRIAI_HTTPS") == "1":
    app.config["SESSION_COOKIE_SECURE"] = True  # the log-in cookie is only sent over HTTPS
    app.config["PREFERRED_URL_SCHEME"] = "https"  # links in emails start with https://
if setting("NUTRIAI_BEHIND_PROXY") == "1":
    # The host's proxy says what the real address, scheme and host were, so log-in alerts
    # show the visitor's IP and email links point at the public address.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config["WTF_CSRF_TIME_LIMIT"] = None  # tokens last as long as the log-in, so a page left open still works
csrf = CSRFProtect(app)  # every POST form must carry the hidden csrf_token field
db.init_app(app)


@app.cli.command("check-gemini")
def check_gemini_command():
    """flask --app app check-gemini : test the Gemini key with one tiny request."""
    ok, message = ai.check_connection()
    print(("OK  " if ok else "PROBLEM  ") + message)


@app.cli.command("send-test-email")
@click.argument("address")
def send_test_email_command(address):
    """flask --app app send-test-email you@example.com : check the MAIL_ settings by sending one email."""
    if not mailer.configured():
        print("PROBLEM  No MAIL_USERNAME and MAIL_PASSWORD found. Put them in .env (see .env.example).")
        return
    if mailer.looks_like_normal_password():
        print("WARNING  MAIL_PASSWORD doesn't look like a Gmail app password. " + app_password_help)
    msg = mailer.build(address, "NutriAI test email", "If you can read this, NutriAI can send email.",
                       "<p>If you can read this, NutriAI can send email.</p>")
    try:
        mailer.deliver(msg)
    except smtplib.SMTPAuthenticationError as e:
        print(f"PROBLEM  The mail server refused the username or password ({e.smtp_code}). " + app_password_help)
        return
    except smtplib.SMTPServerDisconnected as e:
        print(f"PROBLEM  The mail server hung up ({e}). When the connection itself works, this is usually "
              "a password it won't accept. " + app_password_help)
        return
    except Exception as e:
        print(f"PROBLEM  Couldn't send: {e}")
        return
    print(f"OK  Sent a test email to {address} from {mailer.setting('MAIL_USERNAME')}.")


@app.errorhandler(CSRFError)
def csrf_failed(_):
    """A form came without a valid token: old page, or sent from another website."""
    flash("That form had expired, so nothing was changed. Please try again.", "error")
    back = request.referrer or ""
    # Back to the page the form was on, but only if that page is on this site.
    return redirect(back if urlsplit(back).netloc == request.host else url_for("index"))


# --------------------------------------------------------------------------- helpers
@app.before_request
def use_https():
    """Online behind the host's proxy, a page opened over http is sent to its https address
    (the log-in cookie only travels over https), so the host's "Force HTTPS" switch isn't needed."""
    if setting("NUTRIAI_HTTPS") == "1" and setting("NUTRIAI_BEHIND_PROXY") == "1" and request.scheme == "http":
        base = (setting("NUTRIAI_PUBLIC_URL") or "").strip().rstrip("/")
        if not base.startswith("https://"):
            base = "https://" + request.host
        path = request.full_path if request.query_string else request.path
        return redirect(base + path, code=308)  # 308 keeps a form's POST a POST


@app.before_request
def load_request_state():
    if request.endpoint == "static":
        return
    try:
        foods = db.load_foods()
    except sqlite3.OperationalError:
        # The database file was deleted or emptied while the app was running: rebuild it.
        db.setup()
        foods = db.load_foods()
    prices.use_foods(foods)  # so a price changed in the database shows up straight away
    user = db.user_by_id(session["user_id"]) if "user_id" in session else None
    if user is not None:
        stamp = db.password_stamp(user["password_hash"])
        if "stamp" not in session:
            session["stamp"] = stamp  # a log-in from before password stamps existed
        elif session["stamp"] != stamp:
            # The password was changed (here or on another device): this log-in no longer counts.
            session.clear()
            flash("Your password was changed, so please log in again.", "info")
            user = None
    g.user = {**{k: user[k] for k in ("id", "name", "email")}, "verified": bool(user["email_verified"])} \
        if user else None
    if user is None:
        session.pop("user_id", None)  # the account is gone; log them out


def log_in(user_id, password_hash):
    """Start a fresh session for this user, tied to their current password."""
    session.clear()
    session["user_id"] = user_id
    session["stamp"] = db.password_stamp(password_hash)


def password_errors(password, confirm):
    """What's wrong with a new password, as messages (empty if it's fine)."""
    errors = []
    if len(password) < 8:
        errors.append("Password must be at least 8 characters.")
    if password != confirm:
        errors.append("Passwords do not match.")
    return errors


RESET_MAX_AGE_S = 60 * 60  # a reset link works for an hour


def _reset_serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="nutriai-password-reset")


def make_reset_token(user):
    """A signed token for a reset link. It names the user and their current password's
    stamp, so it stops working as soon as the password changes: each link works once."""
    return _reset_serializer().dumps({"id": user["id"], "stamp": db.password_stamp(user["password_hash"])})


def user_from_reset_token(token):
    """The user a reset link is for, or None if it's broken, expired or already used."""
    try:
        data = _reset_serializer().loads(token, max_age=RESET_MAX_AGE_S)
        user = db.user_by_id(int(data["id"]))
    except (BadSignature, KeyError, TypeError, ValueError):  # BadSignature includes expired links
        return None
    if user is None or db.password_stamp(user["password_hash"]) != data.get("stamp"):
        return None
    return user


VERIFY_MAX_AGE_S = 24 * 60 * 60  # a confirm-your-email link works for a day
RESEND_WAIT_S = 60  # at most one new confirmation email a minute


def _verify_serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="nutriai-verify-email")


def make_verify_token(user_id, email):
    """A signed token for a confirm-your-email link. It names the address, so a link
    sent to an old address stops working once the account's address is changed."""
    return _verify_serializer().dumps({"id": user_id, "email": email.lower()})


def user_from_verify_token(token):
    """The user a confirmation link is for, or None if it's broken, expired or for an old address."""
    try:
        data = _verify_serializer().loads(token, max_age=VERIFY_MAX_AGE_S)
        user = db.user_by_id(int(data["id"]))
    except (BadSignature, KeyError, TypeError, ValueError):  # BadSignature includes expired links
        return None
    if user is None or user["email"].lower() != data.get("email"):
        return None
    return user


def send_verification(user_id, name, email):
    mailer.send_verification(name, email, email_link("verify_email", token=make_verify_token(user_id, email)))
    session["verify_sent_at"] = time.time()


def now_label():
    now = datetime.now()
    return f"{now:%A} {now.day} {now:%B %Y} at {now:%H:%M}"


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "info")
            return redirect(url_for("login", next=request.path))
        if not g.user["verified"]:
            return redirect(url_for("verify_email_notice"))
        return view(*args, **kwargs)

    return wrapped


def email_link(endpoint, **values):
    """A full link for an email. Emails are opened on other devices, so a link to the
    address this page was loaded from (often 127.0.0.1, this computer) won't work there.
    NUTRIAI_PUBLIC_URL, e.g. https://nutriai.example.org, gives the address people use."""
    base = (setting("NUTRIAI_PUBLIC_URL") or "").strip().rstrip("/")
    if base:
        return base + url_for(endpoint, **values)
    link = url_for(endpoint, _external=True, **values)
    if urlsplit(link).hostname in ("127.0.0.1", "localhost", "::1"):
        app.logger.warning("Email link %s only works on this computer: set NUTRIAI_PUBLIC_URL to the "
                           "address other people use to open NutriAI.", link)
    return link


def safe_next(target):
    """Only follow ?next= to a page on this site."""
    if target and target.startswith("/") and not target.startswith("//") and not urlsplit(target).netloc:
        return target
    return None


def current_profile():
    """The logged-in user's saved profile, or None if they haven't filled it in yet."""
    return db.get_profile(g.user["id"])


BLANK_PROFILE = {"age": "", "sex": "", "weight_kg": "", "height_cm": "", "activity_level": "",
                 "allergies": [], "restrictions": [], "weekly_budget_kes": "", "preferred_staples": []}


def avoid_list(profile):
    """Everything a plan must leave out: allergies, plus diets that rule out foods (vegetarian, vegan)."""
    return list(profile["allergies"]) + [r for r in profile["restrictions"] if r.lower() in meals.AVOID_FOODS]


def people_label(n):
    return "1 person" if n == 1 else f"{n} people"


def _short_date(d):
    return f"{d.day} {d:%b %Y}"


def build_plan_view(row):
    """A stored plan (from db.get_plan) priced at today's prices, in the shape the templates use."""
    start = date.fromisoformat(row["start_date"])
    days, shop, total = meals.assemble(row["slots"], row["people"], start, row["custom_meals"])
    budget = row["weekly_budget_kes"]
    fits = total <= budget
    days_with_meals = [d for d in days if d["meals"]] or days
    avg = {k: round(sum(d["totals"][k] for d in days_with_meals) / len(days_with_meals))
           for k in ("calories", "protein_g")}
    return {
        "id": row["id"],
        "title": f"Week of {_short_date(start)}",
        "created_at": _short_date(datetime.fromisoformat(row["created_at"])),
        "start_date": start,
        "people": row["people"],
        "notes": row["notes"],
        "weekly_budget_kes": budget,
        "total_cost_kes": total,
        "fits_budget": fits,
        # When over budget: could cheaper meals fix it, or is even the cheapest week too dear?
        "cheapest_kes": None if fits else meals.cheapest_week_cost(row["excluded_allergens"], row["people"],
                                                                   row["custom_meals"]),
        "summary": row["summary"],
        "source": row["source"],
        "avg_calories": avg["calories"],
        "avg_protein_g": avg["protein_g"],
        "meal_count": sum(len(d["meals"]) for d in days),
        "excluded_allergens": row["excluded_allergens"],
        "days": days,
        "shopping_list": shop,
    }


def latest_plan_id():
    ids = db.plan_ids(g.user["id"])
    return ids[0] if ids else None


def load_plan(plan_id):
    """One of the user's plans, ready to show, or None."""
    row = db.get_plan(g.user["id"], plan_id)
    return build_plan_view(row) if row else None


def shortfall(plan, profile):
    """How far a plan falls short of the person's daily needs, or None if it covers them.

    A small budget is allowed, so a week can come in under the calorie or protein
    target; this says by how much, so the plan page can tell the person plainly."""
    if not profile:
        return None
    t = daily_targets(profile)
    kcal, protein = plan["avg_calories"] / t["calories"], plan["avg_protein_g"] / t["protein_g"]
    if kcal >= 0.85 and protein >= 0.8:
        return None
    return {"calories": plan["avg_calories"], "calories_target": t["calories"], "calories_pct": round(kcal * 100),
            "protein_g": plan["avg_protein_g"], "protein_target": t["protein_g"], "protein_pct": round(protein * 100)}


def meal_key(day_idx, meal_type):
    return f"{day_idx}:{meal_type}"


def eaten_in(plan):
    """Which of the plan's meals the user has confirmed eating, and what they cost.

    Returns (set of "day:type" keys, KES spent). Only counts a confirmation if that
    slot still holds the same meal, so nothing stale is charged.
    """
    eaten = db.eaten_meals(plan["id"])
    keys, spent = set(), 0
    for di, d in enumerate(plan["days"]):
        for m in d["meals"]:
            e = eaten.get((di, m["type"]))
            if e and e["name"] == m["name"]:
                keys.add(meal_key(di, m["type"]))
                spent += e["cost"]
    return keys, spent


def plan_history_list():
    """The user's plans, newest first, with their figures at today's prices."""
    history = []
    for pid in db.plan_ids(g.user["id"]):
        p = load_plan(pid)
        history.append({k: p[k] for k in ("id", "title", "created_at", "total_cost_kes", "weekly_budget_kes", "avg_calories")})
    return history


def needs_setup():
    """Where to send someone who can't use a page yet: no profile, or no plan."""
    if current_profile() is None:
        flash("Fill in your profile first, so your plans fit your body and your budget.", "info")
        return redirect(url_for("profile"))
    return None


def parse_profile(form):
    """Read and check the profile form. Returns (profile, errors)."""
    errors = []

    def number(name, label, lo, hi, cast=int):
        raw = form.get(name, "").strip()
        try:
            value = cast(raw)
        except ValueError:
            errors.append(f"{label} must be a number.")
            return None
        if not lo <= value <= hi:
            errors.append(f"{label} must be between {lo} and {hi}.")
        return value

    weight = number("weight_kg", "Weight", 25, 300, float)
    if weight is not None and weight == int(weight):
        weight = int(weight)  # show 64, not 64.0

    sex = form.get("sex", "")
    if sex not in ("female", "male"):
        errors.append("Choose your sex.")
    activity = form.get("activity_level", "")
    if activity not in {key for key, _, _ in meals.ACTIVITY_LEVELS}:
        errors.append("Choose how active you are.")

    def unique(values):
        seen = []
        for v in (v.strip() for v in values):
            if v and v not in seen:
                seen.append(v[:60])
        return seen

    profile = {
        "age": number("age", "Age", 13, 100),
        "sex": sex,
        "weight_kg": weight,
        "height_cm": number("height_cm", "Height", 100, 250),
        "activity_level": activity,
        "allergies": unique(form.getlist("allergies")),
        "restrictions": [r for r in unique(form.getlist("restrictions")) if r in meals.DIETARY_RESTRICTIONS],
        "weekly_budget_kes": number("weekly_budget_kes", "Weekly budget", 1, 1_000_000),
        "preferred_staples": [s for s in unique(form.getlist("preferred_staples")) if s in meals.KENYAN_STAPLES],
    }
    return profile, errors


# "Githeri mix 200g" -> ("Githeri mix", "200g"); "Matoke 4 fingers" -> ("Matoke", "4 fingers");
# "Onion & tomato" -> ("Onion & tomato", ""). Used to list ingredients with the amount on the right.
_AMOUNT = re.compile(r"^(.*?)\s+(x\d+|\d+(?:[./]\d+)?\s*(?:g|kg|ml|l|tsp|tbsp)?(?:\s+(?:bunch|bunches|slices?|fingers?|cups?))?)$")


@app.template_filter("split_amount")
def split_amount(ingredient):
    m = _AMOUNT.match(ingredient.strip())
    return (m.group(1), m.group(2)) if m else (ingredient, "")


@app.template_filter("paragraphs")
def paragraphs(text):
    """The assistant's answers keep their blank-line paragraph breaks: one <p> each."""
    return [p.strip() for p in (text or "").replace("\r", "").split("\n\n") if p.strip()]


@app.context_processor
def inject_globals():
    return {"current_user": g.get("user")}


# --------------------------------------------------------------------------- public pages
@app.route("/")
def index():
    return render_template("index.html")


# Wrong passwords allowed within LOGIN_WINDOW_S: per email, and per address (an address may be
# shared, e.g. a school's Wi-Fi, so it gets more).
LOGIN_WINDOW_S = 15 * 60
LOGIN_LIMITS = (5, 30)


def login_keys(email):
    return [f"email:{email.strip().lower()}", f"ip:{request.remote_addr or 'unknown'}"]


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not email or not password:
            flash("Enter your email and password.", "error")
            return render_template("auth/login.html", email=email), 400
        # Too many wrong passwords for this email, or from this address: wait before trying again.
        # Checked before the password, so guessing on stops telling right from wrong.
        keys = login_keys(email)
        wait = db.login_wait_s(keys, LOGIN_LIMITS, LOGIN_WINDOW_S)
        if wait:
            minutes = max(1, -(-int(wait) // 60))
            flash(f"Too many wrong tries. Wait {minutes} minute{'s' if minutes > 1 else ''} and try again, "
                  "or reset your password.", "error")
            return render_template("auth/login.html", email=email), 429
        user = db.user_by_email(email)
        if user is not None and user["email"] == db.DEMO_EMAIL and not db.demo_allowed():
            user = None  # online, the demo account (public password) can't be used
        if user is None or not check_password_hash(user["password_hash"], password):
            db.add_login_failure(keys)
            # The same message either way, so the form doesn't reveal who has an account.
            flash("That email and password don't match an account.", "error")
            return render_template("auth/login.html", email=email), 400
        db.clear_login_failures(keys[0])
        log_in(user["id"], user["password_hash"])
        if not user["email_verified"]:
            # Not confirmed yet: no alert to an address nobody has proved is theirs.
            return redirect(url_for("verify_email_notice"))
        # Tell the account's owner, so a log-in that wasn't them doesn't go unnoticed.
        mailer.send_login_alert(user["name"], user["email"], now_label(),
                                request.remote_addr or "unknown", mailer.describe_device(request.user_agent.string),
                                email_link("forgot_password"))
        flash("Welcome back!", "success")
        return redirect(safe_next(request.args.get("next")) or url_for("dashboard"))
    return render_template("auth/login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        errors = []
        if not name or not email:
            errors.append("Name and email are required.")
        elif "@" not in email or "." not in email.split("@")[-1]:
            errors.append("Enter a valid email address, like wanjiku@example.com.")
        errors += password_errors(password, confirm)
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("auth/register.html", name=name, email=email), 400
        # The address must be confirmed from an emailed link. Without any mail settings no
        # link can be sent, so the account counts as confirmed (local use only).
        mail_ready = mailer.configured()
        user_id = db.create_user(name[:80], email, password, verified=not mail_ready)
        if user_id is None:
            flash("There's already an account with that email. Log in instead.", "error")
            return render_template("auth/register.html", name=name, email=email), 400
        log_in(user_id, db.user_by_id(user_id)["password_hash"])
        if not mail_ready:
            app.logger.warning("No mail settings: %s was not asked to confirm their email.", email)
            flash("Account created. Set up your health profile to get started.", "success")
            return redirect(url_for("profile"))
        send_verification(user_id, name[:80], email)
        return redirect(url_for("verify_email_notice"))
    return render_template("auth/register.html")


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Email a link to set a new password. The answer is the same whether or not the
    email has an account, so the form can't be used to find out who uses NutriAI."""
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        if not email:
            flash("Enter the email you signed up with.", "error")
            return render_template("auth/forgot.html", email=email, mail_ready=mailer.configured()), 400
        user = db.user_by_email(email)
        if user is not None:
            mailer.send_password_reset(user["name"], user["email"],
                                       email_link("reset_password", token=make_reset_token(user)))
        flash(f"If {email} has a NutriAI account, we've sent it a link to set a new password. "
              "It works for one hour. Check your spam folder if it doesn't arrive.", "success")
        return redirect(url_for("login"))
    return render_template("auth/forgot.html", email="", mail_ready=mailer.configured())


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    user = user_from_reset_token(token)
    if user is None:
        flash("That link has expired or has already been used. Ask for a new one below.", "error")
        return redirect(url_for("forgot_password"))
    if request.method == "POST":
        password, confirm = request.form.get("password", ""), request.form.get("confirm_password", "")
        errors = password_errors(password, confirm)
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("auth/reset.html", token=token), 400
        db.set_password(user["id"], password)
        db.mark_email_verified(user["id"])  # the link reached them, so the address is theirs
        db.clear_login_failures(login_keys(user["email"])[0])  # a new password: no wait to log in
        log_in(user["id"], db.user_by_id(user["id"])["password_hash"])  # other devices are logged out
        mailer.send_password_changed(user["name"], user["email"], now_label(),
                                     email_link("forgot_password"))
        flash("Your password has been changed and you're logged in. "
              "Any other device that was logged in has been logged out.", "success")
        return redirect(url_for("dashboard"))
    return render_template("auth/reset.html", token=token)


@app.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        user = db.user_by_id(g.user["id"])
        current = request.form.get("current_password", "")
        password, confirm = request.form.get("password", ""), request.form.get("confirm_password", "")
        errors = [] if check_password_hash(user["password_hash"], current) else ["Your current password isn't right."]
        errors += password_errors(password, confirm)
        if not errors and password == current:
            errors.append("Choose a password different from your current one.")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("account_password.html"), 400
        db.set_password(user["id"], password)
        log_in(user["id"], db.user_by_id(user["id"])["password_hash"])  # this device stays logged in
        mailer.send_password_changed(user["name"], user["email"], now_label(),
                                     email_link("forgot_password"))
        flash("Password changed. Any other device that was logged in has been logged out.", "success")
        return redirect(url_for("profile"))
    return render_template("account_password.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


# --------------------------------------------------------------------------- confirming the email address
@app.route("/verify-email")
def verify_email_notice():
    """"Check your inbox": shown to a logged-in user whose address isn't confirmed yet."""
    if g.user is None:
        return redirect(url_for("login"))
    if g.user["verified"]:
        return redirect(url_for("dashboard"))
    return render_template("auth/verify.html", email=g.user["email"])


@app.route("/verify-email/resend", methods=["POST"])
def resend_verification():
    if g.user is None:
        return redirect(url_for("login"))
    if g.user["verified"]:
        return redirect(url_for("dashboard"))
    waited = time.time() - session.get("verify_sent_at", 0)
    if waited < RESEND_WAIT_S:
        flash(f"We've just sent one. You can ask again in {int(RESEND_WAIT_S - waited) + 1} seconds.", "info")
    else:
        send_verification(g.user["id"], g.user["name"], g.user["email"])
        flash(f"We've sent a new link to {g.user['email']}.", "success")
    return redirect(url_for("verify_email_notice"))


@app.route("/verify-email/change", methods=["POST"])
def change_unverified_email():
    """Fix a mistyped address before it's confirmed, without making a new account."""
    if g.user is None:
        return redirect(url_for("login"))
    if g.user["verified"]:
        return redirect(url_for("dashboard"))
    email = request.form.get("email", "").strip()
    if "@" not in email or "." not in email.split("@")[-1]:
        flash("Enter a valid email address, like wanjiku@example.com.", "error")
    elif email.lower() == g.user["email"].lower():
        flash("That's the address we already have. Use \"Send it again\" if the email hasn't arrived.", "info")
    elif not db.change_email(g.user["id"], email):
        flash("There's already an account with that email.", "error")
    else:
        send_verification(g.user["id"], g.user["name"], email)
        flash(f"Address changed. We've sent a new link to {email}.", "success")
    return redirect(url_for("verify_email_notice"))


@app.route("/verify-email/<token>")
def verify_email(token):
    user = user_from_verify_token(token)
    if user is None:
        flash("That link has expired or is no longer valid. Log in to get a new one.", "error")
        return redirect(url_for("verify_email_notice") if g.user else url_for("login"))
    if not user["email_verified"]:
        db.mark_email_verified(user["id"])
    if g.user is not None and g.user["id"] == user["id"]:
        flash("Email confirmed. Set up your health profile to get started.", "success")
        return redirect(url_for("profile"))
    # Opened on another device or after logging out: the password is still needed to get in.
    flash("Email confirmed. Log in to continue.", "success")
    return redirect(url_for("login"))


# --------------------------------------------------------------------------- app pages
# The dashboard's menu: one section is shown at a time, picked with ?view=
DASH_VIEWS = ("overview", "meals", "budget", "shopping", "plans")


def dash_view(value):
    return value if value in DASH_VIEWS else "overview"


def dashboard_url(view, anchor=""):
    """Link to one dashboard section; Overview is plain /dashboard."""
    view = dash_view(view)
    return url_for("dashboard", view=None if view == "overview" else view) + anchor


@app.route("/dashboard")
@login_required
def dashboard():
    view = dash_view(request.args.get("view"))
    if (setup := needs_setup()) is not None:
        return setup
    pid = latest_plan_id()
    if pid is None:
        flash("Make your first plan and your dashboard will fill in.", "info")
        return redirect(url_for("generate_plan"))
    plan = load_plan(pid)
    # Budget figures follow this week's plan (it has its own budget from New plan).
    profile = {**current_profile(), "weekly_budget_kes": plan["weekly_budget_kes"]}
    targets = daily_targets(profile)
    now = datetime.now()

    def pct(part, whole):
        return round(part / whole * 100) if whole else 0

    # Each day of the plan, measured against the daily targets
    days = []
    for d in plan["days"]:
        t = d["totals"]
        macros = [
            {"label": "Protein", "key": "protein", "got": t["protein_g"], "target": targets["protein_g"]},
            {"label": "Carbs", "key": "carbs", "got": t["carbs_g"], "target": targets["carbs_g"]},
            {"label": "Fat", "key": "fat", "got": t["fat_g"], "target": targets["fat_g"]},
        ]
        for m in macros:
            m["pct"] = pct(m["got"], m["target"])
            # In plain words, so nobody has to judge the bar themselves
            m["status"] = "low" if m["pct"] < 80 else "high" if m["pct"] > 115 else "ok"
        days.append({
            **d,
            "kcal_pct": pct(t["calories"], targets["calories"]),
            "cost_pct": pct(t["cost_kes"], targets["daily_budget_kes"]),
            "macros": macros,
        })

    # Where the money goes: shopping list grouped by category, biggest first
    by_cat = {}
    for item in plan["shopping_list"]:
        by_cat.setdefault(item["category"], []).append(item)
    spend = [{"category": c,
              "kes": sum(i["est_cost_kes"] for i in items),
              "foods": [i["item"] for i in items]}
             for c, items in by_cat.items()]
    spend.sort(key=lambda s: -s["kes"])
    for s in spend:
        s["share"] = pct(s["kes"], plan["total_cost_kes"])  # share of the week's spend

    budget = plan["weekly_budget_kes"]
    eaten, spent = eaten_in(plan)
    meal_count = sum(len(d["meals"]) for d in plan["days"])
    activity = next((label for key, label, _ in meals.ACTIVITY_LEVELS if key == profile["activity_level"]), "")
    greeting = "Good morning" if now.hour < 12 else "Good afternoon" if now.hour < 17 else "Good evening"

    # "Up next": the meal for this time of day, or failing that the first one today not yet eaten
    today_idx = (now.date() - plan["start_date"]).days  # 0 on the plan's first day
    if not 0 <= today_idx < 7:
        today_idx = 7  # today isn't in this plan's week
    next_meal = None
    today_eaten = 0
    if today_idx < len(plan["days"]):
        today_meals = plan["days"][today_idx]["meals"]
        uneaten = [m for m in today_meals if meal_key(today_idx, m["type"]) not in eaten]
        today_eaten = len(today_meals) - len(uneaten)
        slot = ("Breakfast" if now.hour < 10 else "Lunch" if now.hour < 15
                else "Snack" if now.hour < 17 else "Supper")
        next_meal = next((m for m in uneaten if m["type"] == slot), uneaten[0] if uneaten else None)

    return render_template(
        "dashboard.html",
        view=view,
        profile=profile,
        targets=targets,
        latest_plan=plan,
        history=plan_history_list(),
        days=days,
        today_idx=today_idx,
        next_meal=next_meal,
        today_eaten=today_eaten,
        today_label=f"{now:%A}, {now.day} {now:%B}",
        greeting=greeting,
        spend=spend,
        budget_left=budget - plan["total_cost_kes"],
        budget_used=pct(plan["total_cost_kes"], budget),
        eaten=eaten,
        spent=spent,
        spent_pct=pct(spent, budget),
        spend_left=budget - spent,
        meals_eaten=len(eaten),
        meal_count=meal_count,
        avg_kcal_pct=pct(plan["avg_calories"], targets["calories"]),
        activity_label=activity,
    )


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    shown = current_profile() or BLANK_PROFILE
    if request.method == "POST":
        submitted, errors = parse_profile(request.form)
        if not errors:
            db.save_profile(g.user["id"], submitted)
            flash("Profile saved.", "success")
            cheapest = meals.cheapest_week_cost(avoid_list(submitted), 1)
            if submitted["weekly_budget_kes"] < cheapest:
                flash(f"Heads up: a week of full meals for one person costs about KES {cheapest:,} at today's "
                      f"prices. Your plans will stay within KES {submitted['weekly_budget_kes']:,}, so the meals "
                      f"will be smaller, and each plan will show how far it falls short of what you need.", "info")
            if latest_plan_id() is None:
                return redirect(url_for("generate_plan"))
            return redirect(url_for("dashboard"))
        for e in errors:
            flash(e, "error")
        # Show the form again with what they typed, keeping good values.
        shown = {k: (v if v is not None else request.form.get(k, "")) for k, v in submitted.items()}
    return render_template(
        "profile.html",
        profile=shown,
        activity_levels=meals.ACTIVITY_LEVELS,
        common_allergens=meals.COMMON_ALLERGENS,
        dietary_restrictions=meals.DIETARY_RESTRICTIONS,
        kenyan_staples=meals.KENYAN_STAPLES,
    ), (400 if request.method == "POST" else 200)


def parse_budget(form, field="weekly_budget_kes"):
    """A budget in KES from a form (New plan, Quick meal). Returns (KES, error message or None)."""
    raw = form.get(field, "").strip().replace(",", "")
    try:
        budget = int(float(raw))
    except ValueError:
        return None, "The budget must be a number, like 2100."
    if not 1 <= budget <= 1_000_000:
        return None, "The budget must be between KES 1 and KES 1,000,000."
    return budget, None


def parse_start_date(form):
    """The plan's first day, from New plan. Returns (date, error message or None)."""
    try:
        start = date.fromisoformat(form.get("start_date", "").strip())
    except ValueError:
        return None, "Pick the day your week starts."
    if not -7 <= (start - date.today()).days <= 60:
        return None, "Pick a start day from last week up to two months ahead."
    return start, None


def parse_household(form):
    """How many people the plan is for: 1 to 5 from the buttons, or 6 to 30 typed in
    after choosing "Other". Returns (number, error message or None)."""
    choice = form.get("household_size", "1")
    if choice in ("1", "2", "3", "4", "5"):
        return int(choice), None
    if choice == "other":
        raw = form.get("household_other", "").strip()
        if not raw:
            return None, "Type how many people the plan is for."
        try:
            n = int(raw)
        except ValueError:
            return None, "The number of people must be a whole number, like 7."
        if not 6 <= n <= 30:
            return None, "For 5 people or fewer, pick a button. Otherwise type a number from 6 to 30."
        return n, None
    return None, "Choose how many people the plan is for."


PLAN_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")
PLAN_REQUEST_STALE_S = 5 * 60  # a plan still "working" after this was never finished (server stopped)


def make_plan(profile, household, budget, start):
    """Plan and save a week. Returns (plan id, [(category, message), ...]) to show the person."""
    notes_for_user = []
    notes = request.form.get("notes", "").strip()[:300]
    avoid = avoid_list(profile)
    # Any budget is accepted. Below the cost of a normal week, Gemini is told to make
    # smaller, cheaper meals, and the plan page says how far the week falls short.
    tight = budget < meals.cheapest_week_cost(avoid, household)
    custom, wanted, summary, source = [], None, "", "builtin"
    try:
        # Gemini plans the week around this person; the app still checks every meal.
        custom, wanted, summary, dropped = ai.plan_with_gemini(
            g.user["name"], profile, daily_targets(profile), household, budget, notes,
            db.recent_meal_names(g.user["id"]), avoid, tight=tight)
        source = "gemini"
        if dropped:
            app.logger.info("Gemini plan: %d meals dropped by the safety checks", dropped)
    except Exception as e:  # no key, network, quota, a bad answer: fall back to built-in meals
        if ai.api_key():
            app.logger.warning("Gemini plan failed, using built-in meals: %s", e)
            notes_for_user.append(("info", gemini_unavailable_message(e) + " This week uses our standard meals; "
                                   "make a new plan later for one made around you."))
    # The same budget fit either way: Gemini's week is the starting point, and any slot
    # it left empty or that costs too much is filled from its other meals and the built-in ones.
    slots, fits = meals.pick_week(random.randrange(1, 2**31), avoid, None, budget, household,
                                  extra=custom, start_with=wanted)
    plan_id = db.create_plan(g.user["id"], start.isoformat(), household, budget, avoid, notes, slots,
                             custom, summary, source)
    plan = load_plan(plan_id)
    if fits:
        notes_for_user.append(("success", f"Your 7-day plan for {people_label(household)} is ready: "
                               f"KES {plan['total_cost_kes']:,} of your KES {budget:,} budget."))
    else:
        notes_for_user.append(("error", f"KES {budget:,} doesn't cover even the cheapest meals for "
                               f"{people_label(household)}, so this plan costs KES {plan['total_cost_kes']:,}. "
                               "It's the least we could plan."))
    return plan_id, notes_for_user


def from_script():
    """True for a form main.js sent in the background (it wants JSON back, not a page)."""
    return request.headers.get("X-Requested-With") == "fetch"


def start_tracking():
    """For a long AI form sent with a request id (main.js): note that it's being worked on.
    Returns (request id, None), or (id, the answer to give) if this id was sent before.
    The id is "" when there is nothing to track (no script, or a bad or someone else's id)."""
    rid = request.form.get("request_id", "")
    if not PLAN_REQUEST_ID.fullmatch(rid):
        return "", None
    is_new, earlier = db.start_plan_request(rid, g.user["id"])
    if earlier is not None:
        return rid, plan_request_answer(earlier, from_script())
    return (rid if is_new else ""), None


def finish_tracking(rid, plan_id, notes, anchor=""):
    """Record and show the result: messages for the plan page, then the page itself."""
    if rid:
        db.finish_plan_request(rid, plan_id, notes, anchor)
    for category, text in notes:
        flash(text, category)
    url = url_for("view_plan", plan_id=plan_id) + anchor
    return {"state": "done", "url": url} if from_script() else redirect(url)


def plan_request_answer(row, script):
    """Where a tracked request has got to, for the script (JSON) or a plain form (a redirect)."""
    state = row["state"]
    if state == "working" and time.time() - row["started_s"] > PLAN_REQUEST_STALE_S:
        state = "failed"
    if state == "done":
        url = url_for("view_plan", plan_id=row["plan_id"]) + row["anchor"]
        if not row["shown"]:
            # The page that sent the form may never have got the answer: show its messages now.
            for category, text in row["notes"]:
                flash(text, category)
            db.plan_request_shown(row["request_id"])
        return {"state": "done", "url": url} if script else redirect(url)
    if script:
        return {"state": state}
    flash("Your request is still being worked on. Please look again in a minute." if state == "working"
          else "That request couldn't be finished. Please try again.", "info")
    return redirect(url_for("plan_history"))


@app.route("/plans/requests/<rid>")
@login_required
def plan_request_status(rid):
    """Asked every few seconds by the new-plan page while a plan is being made."""
    row = db.get_plan_request(rid, g.user["id"]) if PLAN_REQUEST_ID.fullmatch(rid) else None
    if row is None:
        return {"state": "unknown"}  # the form never reached the server (or not yet)
    return plan_request_answer(row, True)


@app.route("/plans/new", methods=["GET", "POST"])
@login_required
def generate_plan():
    if (setup := needs_setup()) is not None:
        return setup
    profile = current_profile()
    if request.method == "POST":
        household, error = parse_household(request.form)
        budget, budget_error = parse_budget(request.form)
        start, date_error = parse_start_date(request.form)
        error = error or budget_error or date_error
        if error:
            if from_script():  # the script sends the form the normal way to show the message
                return {"state": "invalid"}, 400
            flash(error, "error")
            return render_template(
                "plans/generate.html", profile=profile, targets=daily_targets(profile), form=request.form
            ), 400
        rid, earlier = start_tracking()
        if earlier is not None:  # the same form sent twice (e.g. a retry): don't plan the week again
            return earlier
        try:
            plan_id, notes = make_plan(profile, household, budget, start)
        except Exception:
            if rid:
                db.fail_plan_request(rid)
            raise
        return finish_tracking(rid, plan_id, notes)
    today = date.today()
    next_monday = date.fromordinal(today.toordinal() + (7 - today.weekday()) % 7)  # today if it's Monday
    return render_template(
        "plans/generate.html", profile=profile, targets=daily_targets(profile),
        form={"start_date": next_monday.isoformat()}
    )


@app.route("/plans/<int:plan_id>")
@login_required
def view_plan(plan_id):
    plan = load_plan(plan_id)
    if plan is None:
        abort(404)
    latest = latest_plan_id()
    eaten, spent = eaten_in(plan) if plan_id == latest else (set(), 0)
    return render_template("plans/view.html", plan=plan, latest_plan_id=latest, eaten=eaten, spent=spent,
                           short=shortfall(plan, current_profile()),
                           changes=db.messages(g.user["id"], f"plan:{plan_id}", 10),
                           meal_threads=db.messages_by_topic(g.user["id"], f"meal:{plan_id}:"),
                           asked=request.args.get("asked", ""), meal_topic=meal_topic)


def _latest_or_404(plan_id):
    """Only the user's latest plan can be shuffled or have meals ticked off."""
    if plan_id != latest_plan_id():
        abort(404)
    return db.get_plan(g.user["id"], plan_id)


@app.route("/plans/<int:plan_id>/shuffle", methods=["POST"])
@login_required
def shuffle_plan(plan_id):
    row = _latest_or_404(plan_id)
    profile = current_profile()
    avoid = avoid_list(profile) if profile else row["excluded_allergens"]
    keep = {k: v["name"] for k, v in db.eaten_meals(plan_id).items() if row["slots"].get(k) == v["name"]}
    # Shuffles draw on this plan's own Gemini meals as well as the built-in ones.
    slots, fits = meals.pick_week(random.randrange(1, 2**31), avoid, keep,
                                  row["weekly_budget_kes"], row["people"], extra=row["custom_meals"])
    db.replace_meals(plan_id, slots, avoid)
    if fits:
        flash("Meals reshuffled. Meals you have already eaten stay as they are, your allergies are still "
              "left out, and the week is still within budget.", "success")
    else:
        flash("Meals reshuffled to the cheapest we have, but the week still costs more than its budget.", "error")
    if request.form.get("back") == "dashboard":
        return redirect(dashboard_url(request.form.get("view")))
    return redirect(url_for("view_plan", plan_id=plan_id))


def gemini_unavailable_message(error=None):
    """What to tell someone when a Gemini request failed, as plainly as the error allows."""
    if not ai.api_key():
        return "The AI assistant isn't switched on: there's no Gemini key on this server."
    text = str(error or "")
    if "RESOURCE_EXHAUSTED" in text or text.startswith("429"):
        # The Gemini key's quota is used up. On the free tier that's a daily limit per model.
        wait = re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?", text)
        hours = int(wait.group(1) or 0) if wait else 0
        minutes = int(wait.group(2) or 0) if wait else 0
        when = (f"in about {hours + (minutes >= 30)} hour{'s' if hours + (minutes >= 30) != 1 else ''}" if hours
                else f"in about {minutes} minute{'s' if minutes != 1 else ''}" if minutes
                else "in a minute" if wait else "later")
        return (f"NutriAI's AI has used up its allowance of requests for now (the Gemini key's limit). "
                f"Please try again {when}.")
    return "We couldn't reach the AI assistant just now. Please try again in a minute."


@app.route("/plans/<int:plan_id>/revise", methods=["POST"])
@login_required
def revise_plan(plan_id):
    """Change the latest plan as the person asks, in their own words."""
    row = _latest_or_404(plan_id)
    wish = " ".join(request.form.get("request", "").split())[:300]
    if not wish:
        if from_script():  # the script sends the form the normal way to show the message
            return {"state": "invalid"}, 400
        flash("Type what you'd like changed, for example \"no fish this week\".", "error")
        return redirect(url_for("view_plan", plan_id=plan_id) + "#change-plan")
    # Like a new plan, this can take a minute: main.js tracks it so a dropped connection isn't lost.
    rid, earlier = start_tracking()
    if earlier is not None:  # the same request sent twice: don't change the plan again
        return earlier
    try:
        notes = change_plan(plan_id, row, wish)
    except Exception:
        if rid:
            db.fail_plan_request(rid)
        raise
    return finish_tracking(rid, plan_id, notes, "#change-plan")


def change_plan(plan_id, row, wish):
    """Ask Gemini to change the plan and apply what's safe. Returns [(category, message)]."""
    profile = current_profile()
    avoid = avoid_list(profile)
    plan = build_plan_view(row)
    locked = {k: v["name"] for k, v in db.eaten_meals(plan_id).items() if row["slots"].get(k) == v["name"]}
    try:
        new_meals, changed, reply, dropped = ai.revise_plan(
            g.user["name"], profile, daily_targets(profile), plan, wish, set(locked), avoid)
    except Exception as e:
        app.logger.warning("Plan change failed: %s", e)
        return [("error", gemini_unavailable_message(e))]

    notes = []
    if changed:
        db.add_custom_meals(plan_id, new_meals)
        custom = db.get_plan(g.user["id"], plan_id)["custom_meals"]
        # The changed meals stay as asked; other meals may be swapped for cheaper ones to keep the budget.
        slots, fits = meals.pick_week(random.randrange(1, 2**31), avoid, {**locked, **changed},
                                      row["weekly_budget_kes"], row["people"], extra=custom,
                                      start_with={**row["slots"], **changed})
        db.replace_meals(plan_id, slots, avoid)
        days = plan["days"]
        notes.append("Changed: " + "; ".join(
            f"{days[di]['day']} {t.lower()} is now {name}" for (di, t), name in sorted(
                changed.items(), key=lambda kv: (kv[0][0], meals.MEAL_ORDER.index(kv[0][1])))) + ".")
        if not fits:
            notes.append("The week now costs more than its budget, even with the cheapest other meals.")
    if dropped:
        notes.append(f"{dropped} suggested meal{'s were' if dropped != 1 else ' was'} left out because "
                     f"{'they' if dropped != 1 else 'it'} broke your allergies, your diet or a meal already eaten.")
    answer = "\n\n".join([reply or "Done."] + notes)
    db.add_messages(g.user["id"], f"plan:{plan_id}", ("user", wish), ("ai", answer))
    return [("success", "Your plan has been updated.") if changed
            else ("info", "Nothing was changed. See the reply below.")]


def meal_topic(plan_id, day_idx, meal):
    """The conversation about one meal. It includes the meal's name, so questions about a
    meal that has since been shuffled away don't show up under the new one."""
    return f"meal:{plan_id}:{day_idx}:{meal['type']}:{meal['name']}"


@app.route("/plans/<int:plan_id>/ask", methods=["POST"])
@login_required
def ask_about_meal(plan_id):
    """A question about one meal of a plan: how to cook it, what to swap it for..."""
    plan = load_plan(plan_id)
    if plan is None:
        abort(404)
    try:
        day_idx = int(request.form.get("day", ""))
        meal = next(m for m in plan["days"][day_idx]["meals"] if m["type"] == request.form.get("meal"))
    except (ValueError, IndexError, StopIteration):
        abort(404)
    question = " ".join((request.form.get("question") or request.form.get("question_text") or "").split())[:300]
    back = redirect(url_for("view_plan", plan_id=plan_id, asked=f"{day_idx}:{meal['type']}") + f"#panel-{day_idx + 1}")
    if not question:
        flash("Type a question about the meal, or pick one of the ready-made ones.", "error")
        return back
    profile = current_profile()
    topic = meal_topic(plan_id, day_idx, meal)
    try:
        reply = ai.answer(g.user["name"], profile, daily_targets(profile), question,
                          db.messages(g.user["id"], topic, 8), ai.meal_context(plan, day_idx, meal))
    except Exception as e:
        app.logger.warning("Meal question failed: %s", e)
        flash(gemini_unavailable_message(e), "error")
        return back
    db.add_messages(g.user["id"], topic, ("user", question), ("ai", reply or "Sorry, I don't have an answer for that."))
    return back


CHAT_IDEAS = ["What can I cook tonight for KES 100?", "How do I get more protein cheaply?",
              "Is my plan good for my weight?", "What should I buy first this week?"]


@app.route("/assistant", methods=["GET", "POST"])
@login_required
def assistant():
    """Ask NutriAI anything about food, meals, nutrition or the budget."""
    if (setup := needs_setup()) is not None:
        return setup
    if request.method == "POST":
        question = " ".join(request.form.get("question", "").split())[:500]
        if not question:
            flash("Type a question first.", "error")
            return redirect(url_for("assistant"))
        profile = current_profile()
        latest = latest_plan_id()
        try:
            reply = ai.answer(g.user["name"], profile, daily_targets(profile), question,
                              db.messages(g.user["id"], "chat", 8),
                              ai.plan_context(load_plan(latest) if latest else None, date.today()))
        except Exception as e:
            app.logger.warning("Assistant failed: %s", e)
            flash(gemini_unavailable_message(e), "error")
            return render_template("assistant.html", thread=db.messages(g.user["id"], "chat"),
                                   ideas=CHAT_IDEAS, question=question)
        db.add_messages(g.user["id"], "chat", ("user", question), ("ai", reply or "Sorry, I don't have an answer for that."))
        return redirect(url_for("assistant") + "#latest")
    return render_template("assistant.html", thread=db.messages(g.user["id"], "chat"), ideas=CHAT_IDEAS, question="")


@app.route("/assistant/clear", methods=["POST"])
@login_required
def clear_assistant():
    db.clear_messages(g.user["id"], "chat")
    flash("Conversation cleared.", "info")
    return redirect(url_for("assistant"))


@app.route("/quick-meal", methods=["GET", "POST"])
@login_required
def quick_meal():
    """One meal for the money someone has now: "KES 250, I have rice and eggs"."""
    if (setup := needs_setup()) is not None:
        return setup
    profile = current_profile()
    result = None
    if request.method == "GET":
        latest = latest_plan_id()
        form = {"people": str(db.get_plan(g.user["id"], latest)["people"]) if latest else "1", "meal_type": ""}
        return render_template("quick_meal.html", form=form, result=None, meal_types=meals.MEAL_ORDER)
    form = request.form
    budget, error = parse_budget(form, "budget_kes")
    try:
        people = int(form.get("people", "1"))
    except ValueError:
        people = 0
    if not error and not 1 <= people <= 30:
        error = "The number of people must be from 1 to 30."
    meal_type = form.get("meal_type", "")
    meal_type = meal_type if meal_type in meals.MEAL_ORDER else ""
    have = " ".join(form.get("have", "").split())[:200]
    if not error:
        try:
            result = ai.quick_meal(g.user["name"], profile, daily_targets(profile), budget, people,
                                   meal_type, have, avoid_list(profile))
        except ai.NoSafeMeal as e:
            app.logger.info("Quick meal: no safe meal (last tried %s)", e)
            error = "We couldn't find a meal without the foods you avoid this time. Please try again."
        except Exception as e:
            app.logger.warning("Quick meal failed: %s", e)
            error = gemini_unavailable_message(e)
    if error:
        flash(error, "error")
    return render_template("quick_meal.html", form=form, result=result, budget=budget, people=people,
                           meal_types=meals.MEAL_ORDER), (400 if error else 200)


@app.route("/plans/<int:plan_id>/eaten", methods=["POST"])
@login_required
def toggle_eaten(plan_id):
    """Confirm (or undo) that a meal was eaten, which moves its cost into money spent."""
    _latest_or_404(plan_id)
    plan = load_plan(plan_id)
    try:
        day_idx = int(request.form.get("day", ""))
        day = plan["days"][day_idx]
    except (ValueError, IndexError):
        abort(404)
    meal = next((m for m in day["meals"] if m["type"] == request.form.get("meal")), None)
    if meal is None:
        abort(404)

    done = db.eaten_meals(plan_id).get((day_idx, meal["type"]))
    if done and done["name"] == meal["name"]:
        db.unset_eaten(plan_id, day_idx, meal["type"])
        flash(f"Undone: {meal['name']} is no longer counted. KES {done['cost']} is back in your budget.", "info")
    else:
        db.set_eaten(plan_id, day_idx, meal["type"], meal["name"], meal["cost_kes"])
        flash(f"Enjoy! KES {meal['cost_kes']} for {meal['name']} taken off your budget.", "success")

    if request.form.get("back") == "dashboard":
        view = dash_view(request.form.get("view"))
        return redirect(dashboard_url(view, f"#dpanel-{day_idx + 1}" if view == "meals" else ""))
    return redirect(url_for("view_plan", plan_id=plan_id) + f"#panel-{day_idx + 1}")


@app.route("/prices")
def price_sources():
    """Every food's price and where it came from, so the plan's costs can be checked."""
    foods = list(prices.FOODS.values())
    counts = {k: sum(f["kind"] == k for f in foods) for k in ("official", "derived", "estimate", "placeholder")}
    return render_template("prices.html", foods=foods, counts=counts, price_label=prices.price_label)


@app.route("/plans")
@login_required
def plan_history():
    return render_template("plans/history.html", history=plan_history_list())


@app.errorhandler(404)
def not_found(_):
    return render_template("errors/404.html"), 404


if __name__ == "__main__":
    app.run(debug=True)
