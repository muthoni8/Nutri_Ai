"""SQLite storage: users, profiles, plans, the meals in each plan, meals eaten,
and food prices.

The database file lives in Flask's instance folder (instance/nutriai.db). It is
created, with the food prices and a demo account, the first time the app starts.
Commands (run from the project folder):
    flask --app app init-db        create any missing tables (keeps existing data)
    flask --app app reset-prices   copy the prices in prices.py into the database
"""
import hashlib
import json
import os
import sqlite3
import time
from datetime import date

import click
from flask import current_app, g
from flask.cli import with_appcontext
from werkzeug.security import generate_password_hash

import prices
from settings import setting

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    email_verified INTEGER NOT NULL DEFAULT 0,      -- 1 once the address is confirmed from an emailed link
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS profiles (
    user_id           INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    age               INTEGER NOT NULL,
    sex               TEXT NOT NULL CHECK (sex IN ('female', 'male')),
    weight_kg         REAL NOT NULL,
    height_cm         INTEGER NOT NULL,
    activity_level    TEXT NOT NULL,
    weekly_budget_kes INTEGER NOT NULL CHECK (weekly_budget_kes > 0),
    allergies         TEXT NOT NULL DEFAULT '[]',   -- JSON lists
    restrictions      TEXT NOT NULL DEFAULT '[]',
    preferred_staples TEXT NOT NULL DEFAULT '[]',
    updated_at        TEXT NOT NULL DEFAULT (datetime('now'))
);

-- One price per food. Edit these rows to update prices; meal costs follow.
CREATE TABLE IF NOT EXISTS foods (
    key        TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    category   TEXT NOT NULL,
    kes        REAL NOT NULL CHECK (kes > 0),        -- price of one unit
    unit       TEXT NOT NULL CHECK (unit IN ('kg', 'l', 'piece')),
    kind       TEXT NOT NULL CHECK (kind IN ('official', 'derived', 'estimate', 'placeholder')),
    source     TEXT NOT NULL DEFAULT '',
    url        TEXT NOT NULL DEFAULT '',
    as_of      TEXT NOT NULL DEFAULT '',
    note       TEXT NOT NULL DEFAULT '',
    piece_kg   REAL,                                 -- weight of one piece/bunch, if bought by count
    count_word TEXT NOT NULL DEFAULT '',
    position   INTEGER NOT NULL DEFAULT 0            -- display order
);

CREATE TABLE IF NOT EXISTS plans (
    id                 INTEGER PRIMARY KEY,
    user_id            INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    start_date         TEXT NOT NULL,                -- ISO date of the Monday-to-Sunday week
    people             INTEGER NOT NULL CHECK (people BETWEEN 1 AND 30),
    weekly_budget_kes  INTEGER NOT NULL CHECK (weekly_budget_kes > 0),
    excluded_allergens TEXT NOT NULL DEFAULT '[]',
    notes              TEXT NOT NULL DEFAULT '',
    created_at         TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS plans_by_user ON plans (user_id, id);

-- Which meal is in each slot of a plan. Costs are worked out from foods when shown.
CREATE TABLE IF NOT EXISTS plan_meals (
    plan_id   INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    day_idx   INTEGER NOT NULL CHECK (day_idx BETWEEN 0 AND 6),
    meal_type TEXT NOT NULL,
    meal_name TEXT NOT NULL,
    PRIMARY KEY (plan_id, day_idx, meal_type)
);

-- Meals made for one plan (by Gemini), on top of the built-in list in meals.py.
CREATE TABLE IF NOT EXISTS plan_custom_meals (
    plan_id     INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    meal_type   TEXT NOT NULL,
    ingredients TEXT NOT NULL,                       -- JSON list of lines like "Beans 100g"
    calories    INTEGER NOT NULL,
    protein_g   INTEGER NOT NULL,
    carbs_g     INTEGER NOT NULL,
    fat_g       INTEGER NOT NULL,
    PRIMARY KEY (plan_id, name)
);

-- Meals the user confirmed eating, with what they cost at the time.
CREATE TABLE IF NOT EXISTS eaten_meals (
    plan_id   INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    day_idx   INTEGER NOT NULL,
    meal_type TEXT NOT NULL,
    meal_name TEXT NOT NULL,
    cost_kes  INTEGER NOT NULL,
    eaten_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (plan_id, day_idx, meal_type)
);

-- What people asked NutriAI's assistant and what it answered. `topic` says which
-- conversation: 'chat' (the assistant page), 'plan:<id>' (changes asked for on a
-- plan) or 'meal:<plan id>:<day>:<meal type>' (questions about one meal).
CREATE TABLE IF NOT EXISTS ai_messages (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    topic      TEXT NOT NULL,
    role       TEXT NOT NULL CHECK (role IN ('user', 'ai')),
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ai_messages_by_topic ON ai_messages (user_id, topic, id);

-- New plans asked for from the new-plan page. A plan takes up to a minute; if the
-- phone's connection drops meanwhile, the page asks for its request_id until it's done.
CREATE TABLE IF NOT EXISTS plan_requests (
    request_id TEXT PRIMARY KEY,                     -- made by the page, random
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    state      TEXT NOT NULL CHECK (state IN ('working', 'done', 'failed')),
    plan_id    INTEGER REFERENCES plans(id) ON DELETE CASCADE,
    notes      TEXT NOT NULL DEFAULT '[]',           -- JSON [[category, message], ...] to show with the plan
    shown      INTEGER NOT NULL DEFAULT 0,           -- 1 once those messages were shown by a status check
    started_s  REAL NOT NULL,                        -- Unix time the request arrived
    anchor     TEXT NOT NULL DEFAULT ''              -- part of the plan page to open, e.g. #change-plan
);

-- Wrong passwords, to slow down guessing: one row per failed log-in for an email ("email:...")
-- and one for the address it came from ("ip:..."). Rows older than the wait are deleted.
CREATE TABLE IF NOT EXISTS login_failures (
    key   TEXT NOT NULL,
    at_s  REAL NOT NULL                                -- Unix time of the failed try
);
CREATE INDEX IF NOT EXISTS login_failures_by_key ON login_failures (key, at_s);
"""

DEMO_EMAIL = "demo@nutriai.test"
DEMO_PASSWORD = "demo1234"


def demo_allowed():
    """The demo account's password is published, so online it is off: it is created and can be
    logged into only on your own computer. NUTRIAI_DEMO=1 or 0 overrides. Online means NUTRIAI_HTTPS=1."""
    choice = setting("NUTRIAI_DEMO")
    if choice in ("0", "1"):
        return choice == "1"
    return setting("NUTRIAI_HTTPS") != "1"


# --------------------------------------------------------------------------- connection
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_app(app):
    # NUTRIAI_DATABASE points at another file (the tests use a temporary one).
    app.config.setdefault("DATABASE", os.environ.get("NUTRIAI_DATABASE") or os.path.join(app.instance_path, "nutriai.db"))
    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    app.cli.add_command(reset_prices_command)
    app.cli.add_command(remove_demo_command)
    with app.app_context():
        setup()


def setup():
    """Create missing tables; on a fresh database also add the prices and a demo account."""
    db = get_db()
    db.executescript(SCHEMA)
    # Columns added after the first release: add them to older databases.
    have = {r["name"] for r in db.execute("PRAGMA table_info(plans)")}
    for column, sql in (("summary", "TEXT NOT NULL DEFAULT ''"), ("source", "TEXT NOT NULL DEFAULT 'builtin'")):
        if column not in have:
            db.execute(f"ALTER TABLE plans ADD COLUMN {column} {sql}")
    if "anchor" not in {r["name"] for r in db.execute("PRAGMA table_info(plan_requests)")}:
        db.execute("ALTER TABLE plan_requests ADD COLUMN anchor TEXT NOT NULL DEFAULT ''")
    if "email_verified" not in {r["name"] for r in db.execute("PRAGMA table_info(users)")}:
        # Accounts made before email confirmation existed count as confirmed.
        db.execute("ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 1")
    if db.execute("SELECT COUNT(*) FROM foods").fetchone()[0] == 0:
        save_foods(prices.SEED_FOODS)
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0 and demo_allowed():
        seed_demo()
    db.commit()


@click.command("init-db")
@with_appcontext
def init_db_command():
    setup()
    click.echo(f"Database ready: {current_app.config['DATABASE']}")


@click.command("reset-prices")
@with_appcontext
def reset_prices_command():
    save_foods(prices.SEED_FOODS)
    get_db().commit()
    click.echo(f"Copied {len(prices.SEED_FOODS)} food prices from prices.py into the database.")


# --------------------------------------------------------------------------- foods
def save_foods(foods):
    get_db().executemany(
        """INSERT INTO foods (key, name, category, kes, unit, kind, source, url, as_of, note, piece_kg, count_word, position)
           VALUES (:key, :name, :category, :kes, :unit, :kind, :source, :url, :as_of, :note, :piece_kg, :count_word, :position)
           ON CONFLICT (key) DO UPDATE SET name = excluded.name, category = excluded.category, kes = excluded.kes,
               unit = excluded.unit, kind = excluded.kind, source = excluded.source, url = excluded.url,
               as_of = excluded.as_of, note = excluded.note, piece_kg = excluded.piece_kg,
               count_word = excluded.count_word, position = excluded.position""",
        [{**f, "key": k, "position": i} for i, (k, f) in enumerate(foods.items())],
    )


def load_foods():
    rows = get_db().execute("SELECT * FROM foods ORDER BY position, name").fetchall()
    return {r["key"]: {k: r[k] for k in r.keys() if k not in ("key", "position")} for r in rows}


# --------------------------------------------------------------------------- users and profiles
def create_user(name, email, password, verified=False):
    """Returns the new user's id, or None if the email is already registered."""
    try:
        cur = get_db().execute(
            "INSERT INTO users (name, email, password_hash, email_verified) VALUES (?, ?, ?, ?)",
            (name, email, generate_password_hash(password), int(verified)))
    except sqlite3.IntegrityError:
        return None
    get_db().commit()
    return cur.lastrowid


def user_by_email(email):
    return get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def user_by_id(user_id):
    return get_db().execute("SELECT id, name, email, password_hash, email_verified FROM users WHERE id = ?",
                            (user_id,)).fetchone()


def mark_email_verified(user_id):
    get_db().execute("UPDATE users SET email_verified = 1 WHERE id = ?", (user_id,))
    get_db().commit()


def change_email(user_id, email):
    """Give an account a new, unconfirmed address. Returns False if another account has it."""
    try:
        get_db().execute("UPDATE users SET email = ?, email_verified = 0 WHERE id = ?", (email, user_id))
    except sqlite3.IntegrityError:
        return False
    get_db().commit()
    return True


def password_stamp(password_hash):
    """A short fingerprint of a password hash. It changes whenever the password does, so
    log-ins and reset links made before a change stop working (the hash itself never leaves here)."""
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def set_password(user_id, password):
    get_db().execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(password), user_id))
    get_db().commit()


_LISTS = ("allergies", "restrictions", "preferred_staples")


def get_profile(user_id):
    row = get_db().execute("SELECT * FROM profiles WHERE user_id = ?", (user_id,)).fetchone()
    if row is None:
        return None
    p = {k: row[k] for k in row.keys() if k not in ("user_id", "updated_at")}
    for k in _LISTS:
        p[k] = json.loads(p[k])
    if p["weight_kg"] == int(p["weight_kg"]):
        p["weight_kg"] = int(p["weight_kg"])  # show 64, not 64.0
    return p


def save_profile(user_id, p):
    values = {**p, **{k: json.dumps(p[k]) for k in _LISTS}, "user_id": user_id}
    get_db().execute(
        """INSERT INTO profiles (user_id, age, sex, weight_kg, height_cm, activity_level, weekly_budget_kes,
                                 allergies, restrictions, preferred_staples)
           VALUES (:user_id, :age, :sex, :weight_kg, :height_cm, :activity_level, :weekly_budget_kes,
                   :allergies, :restrictions, :preferred_staples)
           ON CONFLICT (user_id) DO UPDATE SET age = excluded.age, sex = excluded.sex,
               weight_kg = excluded.weight_kg, height_cm = excluded.height_cm,
               activity_level = excluded.activity_level, weekly_budget_kes = excluded.weekly_budget_kes,
               allergies = excluded.allergies, restrictions = excluded.restrictions,
               preferred_staples = excluded.preferred_staples, updated_at = datetime('now')""",
        values,
    )
    get_db().commit()


# --------------------------------------------------------------------------- plans
def create_plan(user_id, start_date, people, budget, allergies, notes, slots,
                custom_meals=(), summary="", source="builtin"):
    """Save a plan. custom_meals are the meals made for it (by Gemini); source says
    where its meals came from: 'gemini' or 'builtin'."""
    db = get_db()
    cur = db.execute(
        """INSERT INTO plans (user_id, start_date, people, weekly_budget_kes, excluded_allergens, notes, summary, source)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (user_id, start_date, people, budget, json.dumps(list(allergies)), notes, summary, source))
    _write_custom_meals(cur.lastrowid, custom_meals, "OR IGNORE")
    _write_slots(cur.lastrowid, slots)
    db.commit()
    return cur.lastrowid


def _write_custom_meals(plan_id, custom_meals, conflict):
    get_db().executemany(
        f"""INSERT {conflict} INTO plan_custom_meals
               (plan_id, name, meal_type, ingredients, calories, protein_g, carbs_g, fat_g)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [(plan_id, m["name"], m["type"], json.dumps(m["ingredients"]), m["calories"], m["protein_g"],
          m["carbs_g"], m["fat_g"]) for m in custom_meals])


def add_custom_meals(plan_id, custom_meals):
    """Add meals made for a plan after it was made (a change asked for in words).
    A meal with the same name as one already there replaces it."""
    _write_custom_meals(plan_id, custom_meals, "OR REPLACE")
    get_db().commit()


def _write_slots(plan_id, slots):
    get_db().executemany(
        """INSERT INTO plan_meals (plan_id, day_idx, meal_type, meal_name) VALUES (?, ?, ?, ?)
           ON CONFLICT (plan_id, day_idx, meal_type) DO UPDATE SET meal_name = excluded.meal_name""",
        [(plan_id, di, t, name) for (di, t), name in slots.items()])


def replace_meals(plan_id, slots, allergies):
    """Save a reshuffled week (slots not in `slots` are removed)."""
    db = get_db()
    db.execute("DELETE FROM plan_meals WHERE plan_id = ?", (plan_id,))
    _write_slots(plan_id, slots)
    db.execute("UPDATE plans SET excluded_allergens = ? WHERE id = ?", (json.dumps(list(allergies)), plan_id))
    db.commit()


def get_plan(user_id, plan_id):
    """A plan of this user's (None if it isn't theirs), with its meal slots."""
    row = get_db().execute("SELECT * FROM plans WHERE id = ? AND user_id = ?", (plan_id, user_id)).fetchone()
    if row is None:
        return None
    plan = dict(row)
    plan["excluded_allergens"] = json.loads(plan["excluded_allergens"])
    plan["slots"] = {(r["day_idx"], r["meal_type"]): r["meal_name"] for r in get_db().execute(
        "SELECT day_idx, meal_type, meal_name FROM plan_meals WHERE plan_id = ?", (plan_id,))}
    plan["custom_meals"] = [
        {"type": r["meal_type"], "name": r["name"], "ingredients": json.loads(r["ingredients"]),
         "calories": r["calories"], "protein_g": r["protein_g"], "carbs_g": r["carbs_g"], "fat_g": r["fat_g"]}
        for r in get_db().execute("SELECT * FROM plan_custom_meals WHERE plan_id = ?", (plan_id,))]
    return plan


def recent_meal_names(user_id, limit=28):
    """Meal names from the user's latest plan, so a new one can vary from it."""
    return [r[0] for r in get_db().execute(
        """SELECT DISTINCT meal_name FROM plan_meals WHERE plan_id =
               (SELECT id FROM plans WHERE user_id = ? ORDER BY id DESC LIMIT 1) LIMIT ?""", (user_id, limit))]


def plan_ids(user_id):
    """The user's plan ids, newest first."""
    return [r[0] for r in get_db().execute("SELECT id FROM plans WHERE user_id = ? ORDER BY id DESC", (user_id,))]


# --------------------------------------------------------------------------- meals eaten
def start_plan_request(request_id, user_id):
    """Note that a plan is being made. Returns (True, None) if this request is new, or
    (False, row) if it was sent before: row is None if another user's request has this id."""
    conn = get_db()
    conn.execute("DELETE FROM plan_requests WHERE started_s < ?", (time.time() - 24 * 3600,))
    try:
        conn.execute("INSERT INTO plan_requests (request_id, user_id, state, started_s) VALUES (?, ?, 'working', ?)",
                     (request_id, user_id, time.time()))
    except sqlite3.IntegrityError:
        conn.commit()
        return False, get_plan_request(request_id, user_id)
    conn.commit()
    return True, None


def finish_plan_request(request_id, plan_id, notes, anchor=""):
    get_db().execute("UPDATE plan_requests SET state = 'done', plan_id = ?, notes = ?, anchor = ? "
                     "WHERE request_id = ?", (plan_id, json.dumps(notes), anchor, request_id))
    get_db().commit()


def fail_plan_request(request_id):
    get_db().execute("UPDATE plan_requests SET state = 'failed' WHERE request_id = ?", (request_id,))
    get_db().commit()


def plan_request_shown(request_id):
    get_db().execute("UPDATE plan_requests SET shown = 1 WHERE request_id = ?", (request_id,))
    get_db().commit()


def get_plan_request(request_id, user_id):
    row = get_db().execute("SELECT * FROM plan_requests WHERE request_id = ? AND user_id = ?",
                           (request_id, user_id)).fetchone()
    if row is None:
        return None
    return {**dict(row), "notes": [tuple(n) for n in json.loads(row["notes"])]}


def eaten_meals(plan_id):
    """{(day index, meal type): {"name", "cost"}} for one plan."""
    return {(r["day_idx"], r["meal_type"]): {"name": r["meal_name"], "cost": r["cost_kes"]}
            for r in get_db().execute("SELECT * FROM eaten_meals WHERE plan_id = ?", (plan_id,))}


def set_eaten(plan_id, day_idx, meal_type, meal_name, cost_kes):
    get_db().execute(
        """INSERT INTO eaten_meals (plan_id, day_idx, meal_type, meal_name, cost_kes) VALUES (?, ?, ?, ?, ?)
           ON CONFLICT (plan_id, day_idx, meal_type) DO UPDATE SET meal_name = excluded.meal_name,
               cost_kes = excluded.cost_kes, eaten_at = datetime('now')""",
        (plan_id, day_idx, meal_type, meal_name, cost_kes))
    get_db().commit()


def unset_eaten(plan_id, day_idx, meal_type):
    get_db().execute("DELETE FROM eaten_meals WHERE plan_id = ? AND day_idx = ? AND meal_type = ?",
                     (plan_id, day_idx, meal_type))
    get_db().commit()


# --------------------------------------------------------------------------- the assistant
def add_messages(user_id, topic, *messages):
    """Save messages in order, each a (role, text) pair; role is 'user' or 'ai'."""
    get_db().executemany("INSERT INTO ai_messages (user_id, topic, role, text) VALUES (?, ?, ?, ?)",
                         [(user_id, topic, role, text) for role, text in messages])
    get_db().commit()


def messages(user_id, topic, limit=40):
    """The latest `limit` messages in one conversation, oldest first."""
    rows = get_db().execute(
        "SELECT role, text, created_at FROM ai_messages WHERE user_id = ? AND topic = ? ORDER BY id DESC LIMIT ?",
        (user_id, topic, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def messages_by_topic(user_id, prefix):
    """{topic: [messages, oldest first]} for every conversation whose topic starts with `prefix`."""
    out = {}
    for r in get_db().execute(
            "SELECT topic, role, text, created_at FROM ai_messages WHERE user_id = ? AND topic LIKE ? ORDER BY id",
            (user_id, prefix.replace("%", "") + "%")):
        out.setdefault(r["topic"], []).append({k: r[k] for k in ("role", "text", "created_at")})
    return out


def clear_messages(user_id, topic):
    get_db().execute("DELETE FROM ai_messages WHERE user_id = ? AND topic = ?", (user_id, topic))
    get_db().commit()


# --------------------------------------------------------------------------- wrong passwords
def login_wait_s(keys, limits, window_s):
    """Seconds to wait before another try, or 0. `limits` gives the allowed failures for each
    key within `window_s`; once a key reaches its limit, it waits until its oldest one is old enough."""
    db = get_db()
    now = time.time()
    db.execute("DELETE FROM login_failures WHERE at_s < ?", (now - window_s,))
    db.commit()
    wait = 0
    for key, limit in zip(keys, limits):
        rows = db.execute("SELECT at_s FROM login_failures WHERE key = ? ORDER BY at_s DESC LIMIT ?",
                          (key, limit)).fetchall()
        if len(rows) >= limit:
            wait = max(wait, rows[-1]["at_s"] + window_s - now)
    return max(0, wait)


def add_login_failure(keys):
    db = get_db()
    now = time.time()
    db.executemany("INSERT INTO login_failures (key, at_s) VALUES (?, ?)", [(k, now) for k in keys])
    db.commit()


def clear_login_failures(key):
    db = get_db()
    db.execute("DELETE FROM login_failures WHERE key = ?", (key,))
    db.commit()


# --------------------------------------------------------------------------- demo account
def remove_demo():
    """Delete the demo account and everything in it. Returns True if there was one."""
    db = get_db()
    gone = db.execute("DELETE FROM users WHERE email = ?", (DEMO_EMAIL,)).rowcount
    db.commit()
    return bool(gone)


@click.command("remove-demo")
@with_appcontext
def remove_demo_command():
    """flask --app app remove-demo : delete the demo account (its password is public)."""
    click.echo("Demo account deleted." if remove_demo() else "There was no demo account.")


def seed_demo():
    """A ready-made account to look around with: demo@nutriai.test / demo1234."""
    import meals  # here, so db.py can load without the meal list
    prices.use_foods(load_foods())
    user_id = create_user("Wanjiku", DEMO_EMAIL, DEMO_PASSWORD, verified=True)
    profile = meals.SAMPLE_PROFILE
    save_profile(user_id, profile)
    today = date.today()
    monday = date.fromordinal(today.toordinal() - today.weekday())
    slots, _ = meals.pick_week(None, profile["allergies"], None, profile["weekly_budget_kes"], 1)
    create_plan(user_id, monday.isoformat(), 1, profile["weekly_budget_kes"], profile["allergies"], "", slots)
