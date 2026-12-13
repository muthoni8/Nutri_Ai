# NutriAI

NutriAI helps people plan a week of healthy meals they can actually afford. You tell it about yourself (age, weight, how active you are, any allergies) and how much you can spend in a week, and it builds a 7-day meal plan around Kenyan staples, with a shopping list to match.

Its full name is **NutriAI: A Web Based AI-Powered Personalized Nutrition System for Low Income Demographics**. Accounts, profiles, plans and food prices are stored in a SQLite database. Each week's meals are planned by Google Gemini around the person's profile, then checked by the app for allergies, diet and budget. Without a Gemini key it uses a built-in list of 15 Kenyan meals.

## Getting it running

You'll need Python 3. Then:

```bash
python -m venv .venv
.venv\Scripts\activate          # on macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000 in your browser. The first time it starts, the app creates its database at `instance/nutriai.db`, with the food prices and a demo account you can log in with straight away:

- Email: `demo@nutriai.test`
- Password: `demo1234`

Or sign up for your own account. Online (`NUTRIAI_HTTPS=1`) the demo account is never created and can't be logged into, because its password is published here; `NUTRIAI_DEMO=1` turns it back on, and `flask --app app remove-demo` deletes it from a database.

**Turning on Gemini.** Copy `.env.example` to `.env` and put your key from [Google AI Studio](https://aistudio.google.com/apikey) after `GEMINI_API_KEY=`. New keys start with `AQ.`; that is normal. Check it works with `flask --app app check-gemini`, then restart the app. Git ignores `.env`, so the key never reaches GitHub. Without a key everything still works with the built-in meals. A free AI Studio key allows only about 20 requests a day per model (each plan, change, quick meal or question is one, and a quick meal can be two). Once that runs out, the app says so and when to try again, and new plans use the built-in meals. For more, turn on billing for the key in AI Studio, or set `GEMINI_MODEL` in `.env` to another model, which has its own daily allowance. To start again from scratch, stop the app, delete `instance/nutriai.db` and start it again.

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
| `/verify-email`, `/verify-email/<token>` | `auth/verify.html` | After signing up: "check your inbox", send the link again or fix a mistyped address. The emailed link confirms the address; it works for 24 hours. |
| `/forgot-password`, `/reset-password/<token>` | `auth/forgot.html`, `auth/reset.html` | Forgotten password: emails a link to choose a new one. It works once, for an hour. |
| `/account/password` | `account_password.html` | Change your password (linked from Profile) |
| `/profile` | `profile.html` | Your details: age, sex, weight, height, activity level, allergies, diet, weekly budget in KES and the staples you like. Your BMR and daily calories update as you type. |
| `/dashboard` | `dashboard.html` | Your home screen: this week's meals (it opens on today), what each day costs, calories against your target, protein/carbs/fat bars, where your money is going by food group, and your recent plans |
| `/plans/new` | `plans/generate.html` | Settings for your next 7-day plan: budget (any amount), start day, how many people, and notes. Gemini plans the week from these and your profile. |
| `/plans/<id>` | `plans/view.html` | A full plan: breakfast, lunch, supper and a snack for each day, with cost, calories and macros. It also has a shopping list (your ticks are saved on your device) and a print-friendly view. |
| `/plans/<id>/revise` | (form on `plans/view.html`) | "Change this plan in your own words": type a request such as "no fish this week" and Gemini replaces just the meals it needs to. Eaten meals never change, and allergies, diet and budget are checked again. Past requests and replies are listed under the box. |
| `/plans/<id>/ask` | (under each meal on `plans/view.html`) | "Ask about this meal": one tap for "How do I cook it?", "What can I swap it for?" or "Why is it in my plan?", or type your own question. Answers stay under the meal. |
| `/plans` | `plans/history.html` | Your past plans |
| `/assistant` | `assistant.html` | "Ask NutriAI": a chat about food, cooking, nutrition and your budget. It knows your profile, this week's plan (with dates) and today's prices. Clear conversation starts over. |
| `/quick-meal` | `quick_meal.html` | One meal for the money you have now: type an amount, how many people, which meal, and what's already in the kitchen. Gemini suggests a meal; the app prices what to buy, leaves out your allergens (asking Gemini again if needed), and shows the steps to cook it. |
| `/prices` | `prices.html` | Every food's price and where it came from (open to everyone, no login needed) |

### The files

```
app.py          the routes
ai.py           everything asked of Gemini (plans, changes, quick meals, answers), and the checks on what it sends
mailer.py       the confirm-your-email, log-in and password emails, sent through Gmail's SMTP server
settings.py     reads settings from environment variables or .env
wsgi.py         the entry point for a production server (gunicorn / waitress)
tests/          pytest tests (fake Gemini, no real email, temporary database)
nutrition.py    BMR and daily targets using Mifflin-St Jeor (main.js has the same maths for the live preview)
db.py           the SQLite tables and every query (users, profiles, plans, plan_meals, eaten_meals, foods, ai_messages)
meals.py        the meal list, the profile form's options, and the planner that keeps a week within budget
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

**Prices.** No cost is typed in by hand. `prices.py` holds one price per food (per kg, litre or piece) with its source and date, and each meal's cost is its ingredient amounts times those prices, per person. The shopping list adds up the whole week's ingredients, so it always matches the meals, even after a shuffle. Most staples come from Table 3 of the KNBS consumer price report for November 2026; sukuma wiki (September) and cooking oil (October) use the latest month KNBS gave a price for. Foods KNBS doesn't cover use market-price websites or Kenyan shop listings (Carrefour, Nairobi online grocers), marked "est.". The note on each says the range other sellers charge. Every food now has a source. To update a price, edit its row in the `foods` table (any SQLite browser works), or edit `prices.py` and run `flask --app app reset-prices`. Meal costs follow straight away.

**Staying within budget.** A plan never costs more than the weekly budget typed on New plan. Costs are for the whole household: each meal's per-person cost times the number of people. After meals are picked, `pick_week` in `meals.py` keeps swapping the meal that saves the most for the next-cheapest one in its slot until the week fits, never touching meals already eaten. If every meal is already the cheapest it can be, snacks are left out before anything else. Any budget is accepted. When it's below what a normal week costs, Gemini is told money is very tight and makes smaller meals from the cheapest filling foods, and the plan page says how far the week falls short of the person's calories and protein. Without Gemini, the built-in meals can't go below about KES 1,000 a week for one person, so a smaller budget gets the cheapest week possible, marked as over budget. Plans are priced at today's prices every time they're shown, so if food prices rise after a plan is made, it's marked as over budget and Shuffle brings it back within it.

**Emails.** `mailer.py` sends an email with a link to confirm the address when an account is made, and a "new log-in to your account" email each time someone logs in (with the time, browser and device, and IP address), so a log-in that wasn't the owner doesn't go unnoticed. It also sends password reset links and a notice when a password changes. They go through Gmail's SMTP server from the account in `MAIL_USERNAME`, using a Google app password in `MAIL_PASSWORD` (Google Account > Security > turn on 2-Step Verification > App passwords). Put the settings in `.env` (see `.env.example`) and check them with `flask --app app send-test-email you@example.com`. Emails are sent in the background, so signing up and logging in don't wait for the mail service. Until any mail settings are added, each email is written to the app's log instead. A free Gmail account can send about 500 emails a day.

**Confirming the email address.** A new account can't use NutriAI until its address is confirmed. After signing up, the person sees "Check your inbox" and gets an email with a link, signed with the app's secret key and holding the account's id and address. It works for 24 hours; a new one can be asked for once a minute, and a mistyped address can be changed from the same page (which stops the old link working). Opening the link on another device confirms the address but still needs a log-in. Logging in before confirming leads back to "Check your inbox", without a log-in alert. A password reset link also confirms the address, since it reached the owner. Accounts made before this existed, and the demo account, count as confirmed. With no mail settings at all, no link can be sent, so new accounts count as confirmed straight away (fine on your own computer, never online).

**Passwords.** "Forgot your password?" on the log-in page emails a reset link. The link is signed with the app's secret key and holds the user's id and a fingerprint of their current password hash (`db.password_stamp`). So it expires after an hour, and it stops working once the password changes, which makes each link single-use. The form gives the same answer whether or not the email has an account. Each log-in also stores that fingerprint, so changing a password (on Profile > Change password, or with a reset link) logs out every other device, and a "your password was changed" email is sent. The log-in alert's "It wasn't me" button goes straight to the reset page.

**Making or changing a plan on a phone.** A plan takes up to a minute, and phones often drop a request that long (the screen turns off, Wi-Fi naps), which shows "This site can't be reached" even though the plan gets made. So the new-plan page sends its form in the background (`main.js`) with a random request id, which the server records in the `plan_requests` table. If the connection drops, the page asks `/plans/requests/<id>` every few seconds and opens the plan as soon as it's saved, with its message. Sending the same id twice never makes a second plan. "Change my plan" on the plan page works the same way: if its answer is lost, the page asks about the request and reloads the plan once the change is saved, and Gemini is never asked twice for the same change. This needs no background workers, so it works on PythonAnywhere too. Without JavaScript the form is sent the ordinary way.

**Too many wrong passwords.** After 5 wrong passwords for one email within 15 minutes, that email must wait before trying again (even with the right password, so guessing stops telling right from wrong), and the page says how many minutes. One address gets 30 wrong tries across all emails, since a school's or office's Wi-Fi may be shared. The tries are kept in the `login_failures` table. A right password or a password reset clears an email's count.

**Tests.** `pytest` runs them (install with `pip install -r requirements-dev.txt`). Each test gets a fresh temporary database with the demo account. Gemini is replaced by a fake that gives the answers each test sets up, and emails are collected instead of sent. So the tests never touch `instance/nutriai.db`, never use the Gemini quota and never send mail.

**Security.** Passwords are stored hashed (werkzeug). Every form carries a hidden token (Flask-WTF's CSRF protection), so other websites can't submit NutriAI forms in a logged-in person's name. The key that signs log-ins is made at random on first start and kept in `instance/secret_key`, which git ignores. On a server, set the `NUTRIAI_SECRET_KEY` environment variable instead.

**How Gemini is used.** When someone makes a plan, `ai.py` sends Gemini their whole picture: age, sex, weight, height and activity, their calorie and protein targets, allergies, diet, favourite staples, budget, household size, their notes for the week, last week's meals (so the new week is different) and today's food prices. Gemini must answer in a fixed JSON shape: 28 meals built only from foods on the price list, in set units, plus a short note to the person on why the week suits them. The app trusts none of it blindly. It drops any meal with an unknown food, a silly amount, or something the person is allergic to or doesn't eat. It works out every cost itself from the price list, and it keeps the week within budget by swapping in cheaper meals. Any empty slots are filled from the built-in meals. If Gemini can't be reached, the plan is made from the built-in meals instead. A plan's Gemini meals are saved with it, so Shuffle keeps using them.

On the latest plan, people can also ask for changes in their own words. Gemini gets the plan, which meals are already eaten, and the request, and answers with a short reply and only the meals it replaces. Those go through the same checks, so a request like "add peanut butter" from someone with a peanut allergy changes nothing. The changed meals are locked in, and other meals are swapped for cheaper ones if that's needed to stay within budget. Requests and replies are kept in the `ai_messages` table. Every form that asks Gemini shows a "please wait" panel (`partials/ai_wait.html`), because answers take 20 to 60 seconds. Even a one-line prompt takes about 25 seconds with `gemini-3.8-flash`, so the wait comes from Gemini, not from NutriAI.

Questions about a meal ("Ask about this meal") get a short plain-text answer from `ai.answer`. It knows the person's profile and that meal, stays on food, cooking, nutrition and budgets, never suggests their allergens, and points to a health worker for medical questions. The conversation is kept per meal (its topic includes the meal's name, so a shuffled-in meal starts fresh). The Ask NutriAI page uses the same answer function, with the person's current plan (each day with its date, so "tomorrow" means tomorrow) and the price list instead of one meal. It can't change the plan itself; it points people to the change box on the plan page. The menu has seven links once you're logged in, so it switches to the phone menu below 940px.

**Allergies and diets** are checked against the foods actually in a meal, not just its words, so a fish allergy rules out omena, a wheat allergy rules out chapati and bread, and vegetarian and vegan rule out omena, milk and eggs.

## Putting it online

Running it on your own computer (`flask --app app run`) is fine for a demo. To put it on the internet:

1. **Pick a host that runs Python and keeps files between restarts**, because SQLite keeps everything in `instance/nutriai.db`. PythonAnywhere is the simplest (it has a Flask setup page). A small VPS also works. On hosts whose disk is wiped on each deploy (Render's or Railway's free plans), the database would be lost unless you add a persistent disk.
2. **Install:** `pip install -r requirements.txt`, plus a production server: `pip install gunicorn` on Linux, or `pip install waitress` on Windows.
3. **Settings** (in the host's environment variables, or a `.env` file next to `app.py`):
   - `NUTRIAI_SECRET_KEY`: a long random string. Make one with `python -c "import secrets; print(secrets.token_hex(32))"`. Keep it the same between restarts, or everyone gets logged out and reset links stop working.
   - `NUTRIAI_HTTPS=1` once the site is on https (the log-in cookie is then only sent over https, and email links start with https).
   - `NUTRIAI_BEHIND_PROXY=1` if the host puts a proxy in front of the app (PythonAnywhere, Render and nginx do). Log-in alerts then show the visitor's real IP, and email links use the public address.
   - `NUTRIAI_PUBLIC_URL`: the address people type to open NutriAI, such as `https://nutriai.example.org`. Links in emails (confirm your email, reset password) use it. Without it they point at whatever address the page was opened from, and if that's `127.0.0.1` the links only work on your own computer.
   - `MAIL_SEND_NOW=1` on hosts that don't run background threads in web apps (PythonAnywhere). Emails are then sent while the page waits, which adds a second or two to signing up and logging in.
   - `GEMINI_API_KEY`, `MAIL_USERNAME` and `MAIL_PASSWORD`, as above.
4. **Start it** with `gunicorn wsgi:app` (or `waitress-serve --listen=*:8000 wsgi:app`). On PythonAnywhere, point the WSGI file at `from app import app as application`. Never use `flask run --debug` online: the debugger lets anyone who can open the page run code.
5. **Check it:** open the site, make an account (the confirm-your-email link should arrive), and make a plan. Run `flask --app app check-gemini` and `flask --app app send-test-email you@example.com` on the server.

The free Gemini tier (about 20 requests a day) won't cover more than a few people using it, so turn on billing for real use.

### On PythonAnywhere (free Beginner account)

NutriAI is meant to run at https://muthonidianaah.pythonanywhere.com. The free account keeps files, so the SQLite database works unchanged.

**The quick way.** On the Web tab you need a web app (the "Hello from Flask!" one is fine; if there isn't one, Add a new web app > Flask). Then open **Consoles > Bash** and paste:

```
bash <(curl -fsSL https://raw.githubusercontent.com/muthoni8/Nutri_Ai/main/deploy/pythonanywhere.sh)
```

It downloads the code to `~/Nutri_Ai`, installs what it needs, asks for your Gemini key, Gmail address and Gmail app password (typed in the console, never shown), writes `~/Nutri_Ai/.env` with a new secret key and the online settings, points the web app's WSGI file at NutriAI, and restarts the site. Open the site a minute later. Run the same line again to update: `.env` and the database are kept. The app sends http visits to https itself, and Flask serves `/static/`, so nothing else needs setting on the Web tab. The web app's **Python version** (Web tab) must be 3.11 or newer, because the Gemini package needs it. (If you set a virtualenv on the Web tab, clear it: the script installs packages for your user instead.)

**By hand**, if you'd rather:

1. **Consoles > Bash:** `git clone https://github.com/muthoni8/Nutri_Ai.git`, then `pip3.12 install --user -r Nutri_Ai/requirements.txt` (use your web app's Python version), and create `~/Nutri_Ai/.env` with `GEMINI_API_KEY`, `MAIL_USERNAME`, `MAIL_PASSWORD`, a new `NUTRIAI_SECRET_KEY`, and:
   ```
   NUTRIAI_PUBLIC_URL=https://muthonidianaah.pythonanywhere.com
   NUTRIAI_HTTPS=1
   NUTRIAI_BEHIND_PROXY=1
   MAIL_SEND_NOW=1
   ```
2. **Web tab:** open the WSGI configuration file and replace everything in it with:
   ```python
   import os, sys
   path = "/home/muthonidianaah/Nutri_Ai"
   if path not in sys.path:
       sys.path.insert(0, path)
   os.chdir(path)
   from app import app as application
   ```
   Save, then click Reload.

**Data:** a new site starts with an empty database (and no demo account). To keep existing accounts, upload `instance/nutriai.db` in the Files tab to `Nutri_Ai/instance/`, run `cd ~/Nutri_Ai && flask --app app remove-demo` in a Bash console, then Reload.

Free-account limits: one site, 512 MB of disk, about 100 seconds of processor time a day (waiting for Gemini or Gmail doesn't count), outside access only to approved sites, and email only through Gmail. Log in at least once a month and click "Run until 1 month from today" on the Web tab, or the site is switched off (PythonAnywhere emails a week before).

## Photo and video credits

- Landing page meal: Victor Birai ([@tekniq](https://unsplash.com/@tekniq) on Unsplash)
- "How it works" photos: Ahmed Nasiru, Photos By Beks and Keesha's Kitchen (Unsplash)
- Log in / sign up video: from Pexels

## What's next

1. Try plans, changes and questions for different profiles (diets, allergies, big households, tiny budgets). Watch the log for how many meals the safety checks drop.
2. Replace shop-listing prices with official ones when KNBS publishes them (see `/prices`; "est." marks them).
3. Turn on Gemini billing (or wait for the daily reset) before more than a few people use the AI features.
