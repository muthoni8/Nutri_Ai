"""NutriAI - Flask entry point (frontend scaffold).

The routes here render the Jinja2 templates with mock data so the interface can
be reviewed end to end. Every place where real logic belongs (SQLite, password
hashing, Gemini API calls) is marked with a TODO.
"""
import os
import random
import re
from datetime import datetime
from functools import wraps

from flask import Flask, flash, redirect, render_template, request, session, url_for

import mock_data
import prices
from nutrition import daily_targets

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("NUTRIAI_SECRET_KEY", "dev-only-change-me")


# --------------------------------------------------------------------------- helpers
def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user" not in session:
            flash("Please log in to continue.", "info")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def current_profile():
    """The logged-in user's profile: what they last saved, else the sample one."""
    # TODO: load from the profiles / allergies tables once SQLite is in.
    return session.get("profile") or dict(mock_data.PROFILE)


def current_plan():
    """The latest plan, with the meals the user last shuffled to (if they did)."""
    seed = session.get("plan_seed")
    if seed is None:
        return mock_data.PLAN
    keep = {(int(k.split(":")[0]), k.split(":")[1]): v["name"] for k, v in session.get("eaten", {}).items()}
    return mock_data.shuffled_plan(seed, current_profile()["allergies"], keep)


def meal_key(day_idx, meal_type):
    return f"{day_idx}:{meal_type}"


def eaten_in(plan):
    """Which of the plan's meals the user has confirmed eating, and what they cost.

    Returns (set of "day:type" keys, KES spent). Only counts a confirmation if that
    slot still holds the same meal, so nothing stale is charged.
    TODO: store these as rows in SQLite (user, plan, day, meal, cost, eaten_at).
    """
    eaten = session.get("eaten", {})
    keys, spent = set(), 0
    for di, d in enumerate(plan["days"]):
        for m in d["meals"]:
            k = meal_key(di, m["type"])
            if eaten.get(k, {}).get("name") == m["name"]:
                keys.add(k)
                spent += eaten[k]["cost"]
    return keys, spent


def plan_history_list():
    """Saved plans, with the latest one's figures matching any shuffle."""
    plan = current_plan()
    return [{**p, "avg_calories": plan["avg_calories"], "total_cost_kes": plan["total_cost_kes"]} if p["id"] == plan["id"] else p
            for p in mock_data.PLAN_HISTORY]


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
    if activity not in {key for key, _, _ in mock_data.ACTIVITY_LEVELS}:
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
        "restrictions": [r for r in unique(form.getlist("restrictions")) if r in mock_data.DIETARY_RESTRICTIONS],
        "weekly_budget_kes": number("weekly_budget_kes", "Weekly budget", 300, 1_000_000),
        "preferred_staples": [s for s in unique(form.getlist("preferred_staples")) if s in mock_data.KENYAN_STAPLES],
    }
    return profile, errors


# "Githeri mix 200g" -> ("Githeri mix", "200g"); "Matoke 4 fingers" -> ("Matoke", "4 fingers");
# "Onion & tomato" -> ("Onion & tomato", ""). Used to list ingredients with the amount on the right.
_AMOUNT = re.compile(r"^(.*?)\s+(x\d+|\d+(?:[./]\d+)?\s*(?:g|kg|ml|l|tsp|tbsp)?(?:\s+(?:bunch|bunches|slices?|fingers?|cups?))?)$")


@app.template_filter("split_amount")
def split_amount(ingredient):
    m = _AMOUNT.match(ingredient.strip())
    return (m.group(1), m.group(2)) if m else (ingredient, "")


@app.context_processor
def inject_globals():
    return {"current_user": session.get("user")}


# --------------------------------------------------------------------------- public pages
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        if not email or not password:
            flash("Enter your email and password.", "error")
            return render_template("auth/login.html", email=email), 400
        # TODO: look the user up in SQLite and check the hash (werkzeug.security).
        session["user"] = {"name": mock_data.USER["name"], "email": email}
        flash("Welcome back!", "success")
        return redirect(request.args.get("next") or url_for("dashboard"))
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
        if len(password) < 8:
            errors.append("Password must be at least 8 characters.")
        if password != confirm:
            errors.append("Passwords do not match.")
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("auth/register.html", name=name, email=email), 400
        # TODO: insert into users table with generate_password_hash(password).
        session["user"] = {"name": name, "email": email}
        flash("Account created. Set up your health profile to get started.", "success")
        return redirect(url_for("profile"))
    return render_template("auth/register.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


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
    profile = current_profile()
    plan = current_plan()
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

    budget = profile["weekly_budget_kes"]  # the budget they have now, so profile edits show up
    eaten, spent = eaten_in(plan)
    meal_count = sum(len(d["meals"]) for d in plan["days"])
    activity = next((label for key, label, _ in mock_data.ACTIVITY_LEVELS if key == profile["activity_level"]), "")
    greeting = "Good morning" if now.hour < 12 else "Good afternoon" if now.hour < 17 else "Good evening"

    # "Up next": the meal for this time of day, or failing that the first one today not yet eaten
    today_idx = now.weekday()  # Monday = 0, the same order as the plan's days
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
    shown = current_profile()
    if request.method == "POST":
        submitted, errors = parse_profile(request.form)
        if not errors:
            # TODO: save to the profiles / allergies tables instead of the session.
            session["profile"] = submitted
            flash("Profile saved.", "success")
            return redirect(url_for("dashboard"))
        for e in errors:
            flash(e, "error")
        # Show the form again with what they typed, keeping good values.
        shown = {k: (v if v is not None else request.form.get(k, "")) for k, v in submitted.items()}
    return render_template(
        "profile.html",
        profile=shown,
        activity_levels=mock_data.ACTIVITY_LEVELS,
        common_allergens=mock_data.COMMON_ALLERGENS,
        dietary_restrictions=mock_data.DIETARY_RESTRICTIONS,
        kenyan_staples=mock_data.KENYAN_STAPLES,
    ), (400 if request.method == "POST" else 200)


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


@app.route("/plans/new", methods=["GET", "POST"])
@login_required
def generate_plan():
    profile = current_profile()
    if request.method == "POST":
        household, error = parse_household(request.form)
        if error:
            flash(error, "error")
            return render_template(
                "plans/generate.html", profile=profile, targets=daily_targets(profile), form=request.form
            ), 400
        # TODO: build the prompt (for `household` people), call Gemini with a JSON response
        # schema, validate allergens + budget, save the plan, then redirect to it.
        people = "1 person" if household == 1 else f"{household} people"
        flash(f"Your 7-day plan for {people} is ready (sample data).", "success")
        return redirect(url_for("view_plan", plan_id=mock_data.PLAN["id"]))
    return render_template(
        "plans/generate.html", profile=profile, targets=daily_targets(profile), form={}
    )


@app.route("/plans/<int:plan_id>")
@login_required
def view_plan(plan_id):
    plan = mock_data.get_plan(plan_id)
    if plan is None:
        return render_template("errors/404.html"), 404
    if plan_id == mock_data.PLAN["id"]:
        plan = current_plan()
    eaten, spent = eaten_in(plan) if plan_id == mock_data.PLAN["id"] else (set(), 0)
    return render_template("plans/view.html", plan=plan, latest_plan_id=mock_data.PLAN["id"],
                           eaten=eaten, spent=spent)


@app.route("/plans/<int:plan_id>/shuffle", methods=["POST"])
@login_required
def shuffle_plan(plan_id):
    if plan_id != mock_data.PLAN["id"]:
        return render_template("errors/404.html"), 404
    # A new random seed picks a new set of meals; keeping only the seed keeps the cookie small.
    session["plan_seed"] = random.randrange(1, 2**31)
    flash("Meals reshuffled. Meals you have already eaten stay as they are, and your allergies are still left out.", "success")
    if request.form.get("back") == "dashboard":
        return redirect(dashboard_url(request.form.get("view")))
    return redirect(url_for("view_plan", plan_id=plan_id))


@app.route("/plans/<int:plan_id>/eaten", methods=["POST"])
@login_required
def toggle_eaten(plan_id):
    """Confirm (or undo) that a meal was eaten, which moves its cost into money spent."""
    if plan_id != mock_data.PLAN["id"]:
        return render_template("errors/404.html"), 404
    plan = current_plan()
    try:
        day_idx = int(request.form.get("day", ""))
        day = plan["days"][day_idx]
    except (ValueError, IndexError):
        return render_template("errors/404.html"), 404
    meal = next((m for m in day["meals"] if m["type"] == request.form.get("meal")), None)
    if meal is None:
        return render_template("errors/404.html"), 404

    eaten = dict(session.get("eaten", {}))
    k = meal_key(day_idx, meal["type"])
    if eaten.get(k, {}).get("name") == meal["name"]:
        eaten.pop(k)
        flash(f"Undone: {meal['name']} is no longer counted. KES {meal['cost_kes']} is back in your budget.", "info")
    else:
        eaten[k] = {"name": meal["name"], "cost": meal["cost_kes"]}
        flash(f"Enjoy! KES {meal['cost_kes']} for {meal['name']} taken off your budget.", "success")
    session["eaten"] = eaten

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
