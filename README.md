# NutriAI

NutriAI helps people plan a week of healthy meals they can actually afford. You tell it about yourself (age, weight, how active you are, any allergies) and how much you can spend in a week, and it builds a 7-day meal plan around Kenyan staples, with a shopping list to match.

Its full name is **NutriAI: A Web Based AI-Powered Personalized Nutrition System for Low Income Demographics**. This repo is the frontend for now. The pages, styling and interactions are done, and the data behind them is still sample data while the backend gets built.

## Getting it running

You'll need Python 3. Then:

```bash
python -m venv .venv
.venv\Scripts\activate          # on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000 in your browser. Login isn't wired up yet, so any email and password will get you in.

## What's inside

The plan is to use Flask, SQLite and the Google Gemini API, so I kept the frontend simple and close to how Flask likes to work:

- **Jinja2 templates**, rendered on the server.
- **Plain CSS**, with no framework and nothing loaded from a CDN. A lot of the people this is for are on phones with slow or expensive data, so the pages are built mobile-first and kept light.
- **Plain JavaScript**, only for extras. Every page still works with JavaScript turned off.

### The pages

| Route | Template | What you'll find there |
|---|---|---|
| `/` | `index.html` | The landing page |
| `/register`, `/login` | `auth/*.html` | Sign up and log in |
| `/profile` | `profile.html` | Your details: age, sex, weight, height, activity level, allergies, diet, weekly budget in KES and the staples you like. Your BMR and daily calories update as you type. |
| `/dashboard` | `dashboard.html` | Your home screen: this week's meals (it opens on today), what each day costs, calories against your target, protein/carbs/fat bars, where your money is going by food group, and your recent plans |
| `/plans/new` | `plans/generate.html` | Settings for your next 7-day plan. This is where the Gemini call will go. |
| `/plans/<id>` | `plans/view.html` | A full plan: breakfast, lunch, supper and a snack for each day, with cost, calories and macros. It also has a shopping list (your ticks are saved on your device) and a print-friendly view. |
| `/plans` | `plans/history.html` | Your past plans |
| `/prices` | `prices.html` | Every food's price and where it came from (open to everyone, no login needed) |

### The files

```
app.py          the routes (look for the TODOs: that's where SQLite, password hashing and Gemini go)
nutrition.py    BMR and daily targets using Mifflin-St Jeor (main.js has the same maths for the live preview)
mock_data.py    a sample profile and plan, in the same JSON shape Gemini should send back
prices.py       food prices with their sources; meal costs and shopping lists are worked out from these
templates/      the pages and the shared bits (partials)
static/css/main.css
static/js/main.js
```

If you change the formula in `nutrition.py`, change it in `main.js` too, or the live preview on the profile page will disagree with the real numbers.

## A few design notes

**Colours.** The main colour is royal blue (`#4169e1`, the `--brand-*` variables in `main.css`). I only use green where it means "this is fine": success messages, OK badges, the budget meter, and breakfast on the meal cards.

**The landing page.** The top section shows a Kenyan home meal (ugali, stew and more in enamel sufurias) as a still photo, with a warm dark shade on the left so the white text stays readable and the food keeps its colour on the right. Headings use a serif font and the page sits on a warm off-white background, the same as the dashboard, so the two feel like one product.

The header sits see-through on top of that photo and turns solid white once you scroll or open the menu on a phone. Just below, a sample "Tuesday" card slides into view, followed by the "How it works" steps.

**Log in and sign up.** These screens are split in two: the form on one side, and a short looping video of a man enjoying a meal on the other, with three lines about NutriAI taking turns. On a phone the video becomes a banner above the form. The original clip was a 26.7 MB 4K file, so I cut it down to 951 KB for desktop and 216 KB for phones. If you have JavaScript off, "reduce motion" on or data saver on, you only see a still frame and the video is never downloaded.

**Keeping it light.** Photos are WebP and come in more than one size, so phones download smaller files. The "How it works" photos only load when you scroll to them.

**Prices.** No cost is typed in by hand. `prices.py` holds one price per food (per kg, litre or piece) with its source and date, and each meal's cost is its ingredient amounts times those prices, per person. The shopping list adds up the whole week's ingredients, so it always matches the meals, even after a shuffle. Most staples come from the KNBS monthly consumer price survey (Sep to Nov 2026). Foods KNBS doesn't cover use market-price websites and are marked "est.". A few (millet flour, arrowroots, matoke, managu, bread, green maize and tea leaves) have no published price yet, so they use a typical figure until a source is found. To update prices, edit the figures in `prices.py`; everything else follows.

## Photo and video credits

- Landing page meal: Victor Birai ([@tekniq](https://unsplash.com/@tekniq) on Unsplash)
- "How it works" photos: Ahmed Nasiru, Photos By Beks and Keesha's Kitchen (Unsplash)
- Log in / sign up video: from Pexels
- Market photo (`auth-market-*.webp`, not used right now but kept in case it comes back): Ivan Sabayuki (Unsplash)

## What's next

1. Set up the SQLite database (users, profiles, allergies, meal plans, meals, shopping items, and a `foods` table seeded from `prices.py`) and replace the sample data.
2. Hash passwords with `werkzeug.security` and add CSRF protection (Flask-WTF, for example).
3. Connect Gemini in `generate_plan`, asking for a response that matches the shape of `mock_data.PLAN`. Before a plan gets saved, throw it out if it contains something the person is allergic to or costs more than their budget.
