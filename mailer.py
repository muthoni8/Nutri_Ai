"""Emails NutriAI sends: a link to confirm the email address when an account is made,
an alert on each log-in, a link to reset a forgotten password, and a notice when a
password is changed.

Sent through Resend (https://resend.com) if RESEND_API_KEY is set, otherwise through
Gmail's SMTP server (or any other), in the background, so signing up or logging in
never waits for the mail service. If neither is set up, each email is written to the
app's log instead, so nothing breaks.

Settings (environment variables, or .env in the project folder):
  Resend (used when RESEND_API_KEY is set)
    RESEND_API_KEY  an API key from resend.com/api-keys (starts with re_)
    MAIL_FROM       the sender, e.g. "NutriAI <noreply@your-domain.com>", on a domain
                    verified in Resend. Defaults to Resend's test sender
                    onboarding@resend.dev, which only delivers to your own Resend account.
  SMTP, e.g. Gmail (used otherwise)
    MAIL_USERNAME   the Gmail address that sends, e.g. nutriai.app@gmail.com
    MAIL_PASSWORD   a Google "app password" for that account (not its normal password)
    MAIL_SERVER     optional; defaults to smtp.gmail.com
    MAIL_PORT       optional; defaults to 587 (STARTTLS)
  Both
    MAIL_FROM_NAME  optional; the sender's name, defaults to NutriAI
"""
import html
import json
import logging
import smtplib
import ssl
import threading
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, parseaddr

from settings import setting

log = logging.getLogger("nutriai.mail")
TIMEOUT_S = 20
RESEND_URL = "https://api.resend.com/emails"
RESEND_TEST_SENDER = "onboarding@resend.dev"


class MailError(Exception):
    """The mail service refused a message; the text says why."""


def provider():
    """Which service sends: "resend", "smtp", or None if neither is set up."""
    if setting("RESEND_API_KEY"):
        return "resend"
    if setting("MAIL_USERNAME") and setting("MAIL_PASSWORD"):
        return "smtp"
    return None


def configured():
    return provider() is not None


def sender():
    """The From address, as "Name <address>"."""
    name = setting("MAIL_FROM_NAME", "NutriAI")
    if provider() == "resend":
        given = setting("MAIL_FROM", "")
        if given:
            shown, address = parseaddr(given)
            return formataddr((shown or name, address))
        return formataddr((name, RESEND_TEST_SENDER))
    return formataddr((name, setting("MAIL_USERNAME", "nutriai@localhost")))


def uses_resend_test_sender():
    """True if Resend is sending from onboarding@resend.dev, which reaches only the account owner."""
    return provider() == "resend" and parseaddr(sender())[1] == RESEND_TEST_SENDER


def looks_like_normal_password():
    """True if sending through Gmail with a password that isn't shaped like an app password
    (16 lowercase letters). Gmail refuses a normal account password from apps."""
    if provider() != "smtp" or "gmail.com" not in setting("MAIL_SERVER", "smtp.gmail.com"):
        return False
    p = (setting("MAIL_PASSWORD") or "").replace(" ", "")
    return not (len(p) == 16 and p.isalpha() and p.isascii())


def build(to, subject, text, html_body):
    """One message, ready for deliver(). Raises ValueError for an address that can't be used."""
    address = parseaddr(to)[1]
    if "@" not in address or any(c in to for c in "\r\n"):
        raise ValueError(f"not an email address: {to!r}")
    return {"from": sender(), "to": to, "subject": subject, "text": text, "html": html_body}


def deliver(msg):
    """Send one message now. Raises if the service refuses it."""
    if provider() == "resend":
        _deliver_resend(msg)
    else:
        _deliver_smtp(msg)


def _deliver_resend(msg):
    body = json.dumps({"from": msg["from"], "to": [msg["to"]], "subject": msg["subject"],
                       "text": msg["text"], "html": msg["html"]}).encode()
    request = urllib.request.Request(RESEND_URL, data=body, method="POST", headers={
        "Authorization": "Bearer " + setting("RESEND_API_KEY").strip(),
        "Content-Type": "application/json",
        # Resend's firewall turns away Python's default User-Agent
        "User-Agent": "NutriAI/1.0",
    })
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            response.read()
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode() or "{}").get("message", "")
        except ValueError:
            detail = ""
        raise MailError(f"Resend refused the email ({e.code}): {detail or e.reason}") from None
    except urllib.error.URLError as e:
        raise MailError(f"Couldn't reach Resend: {e.reason}") from None


def _deliver_smtp(msg):
    email = EmailMessage()
    email["Subject"] = msg["subject"]
    email["From"] = msg["from"]
    email["To"] = msg["to"]
    email.set_content(msg["text"])
    email.add_alternative(msg["html"], subtype="html")
    password = setting("MAIL_PASSWORD").replace(" ", "")  # Google shows app passwords in groups of four
    port = int(setting("MAIL_PORT", "587"))
    context = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(setting("MAIL_SERVER", "smtp.gmail.com"), port, timeout=TIMEOUT_S, context=context)
    else:
        server = smtplib.SMTP(setting("MAIL_SERVER", "smtp.gmail.com"), port, timeout=TIMEOUT_S)
    with server:
        if port != 465:
            server.starttls(context=context)
        server.login(setting("MAIL_USERNAME"), password)
        server.send_message(email)


def send(to, subject, text, html_body):
    """Send in the background. Problems are logged, never shown to the person."""
    if not configured():
        log.info("Email not sent (no RESEND_API_KEY or MAIL_USERNAME/MAIL_PASSWORD set). To %s: %s\n%s",
                 to, subject, text)
        return None
    try:
        msg = build(to, subject, text, html_body)
    except (ValueError, TypeError) as e:  # e.g. an address that can't be used
        log.warning("Email to %s not sent: %s", to, e)
        return None

    def run():
        try:
            deliver(msg)
            log.info("Email sent to %s: %s", to, subject)
        except Exception as e:
            log.warning("Email to %s failed: %s", to, e)

    if setting("MAIL_SEND_NOW", "").strip().lower() in ("1", "true", "yes"):
        # Hosts such as PythonAnywhere don't run background threads in web apps, so send
        # while the page waits (a second or two).
        run()
        return None
    thread = threading.Thread(target=run, name="nutriai-mail", daemon=True)
    thread.start()
    return thread


# --------------------------------------------------------------------------- the emails
def _page(title, paragraphs, button=None, small=None):
    """A plain, light HTML email. `paragraphs` are already-escaped HTML strings; `small`
    is a plain-text line in small print after the button."""
    body = "".join(f'<p style="margin:0 0 14px">{p}</p>' for p in paragraphs)
    if button:
        label, url = button
        body += (f'<p style="margin:22px 0"><a href="{html.escape(url)}" style="background:#4169e1;color:#fff;'
                 f'padding:11px 20px;border-radius:8px;text-decoration:none;font-weight:600">{html.escape(label)}</a></p>')
    if small:
        body += f'<p style="margin:0;font-size:13px;color:#6b7385">{html.escape(small)}</p>'
    return f"""<!DOCTYPE html><html><body style="margin:0;background:#f6f7fb;font-family:Segoe UI,Roboto,Arial,sans-serif;color:#1a1f2e">
<div style="max-width:520px;margin:0 auto;padding:28px 20px">
<p style="margin:0 0 18px;font-size:22px;font-weight:700;color:#2547b8">NutriAI</p>
<div style="background:#fff;border:1px solid #dde2ec;border-radius:12px;padding:24px;font-size:15px;line-height:1.55">
<h1 style="margin:0 0 14px;font-size:20px">{html.escape(title)}</h1>{body}</div>
<p style="margin:16px 0 0;font-size:12px;color:#6b7385">You're getting this because this address was used for a NutriAI account.</p>
</div></body></html>"""


def send_verification(name, email, verify_url):
    """Welcome, with the link that confirms this address belongs to the person signing up."""
    first = _first(name)
    text = (f"Hi {first},\n\n"
            "Welcome to NutriAI! Please confirm your email address to finish making your account:\n\n"
            f"{verify_url}\n\n"
            "The link works for 24 hours. After that, log in and ask for a new one.\n\n"
            "Then fill in your health profile (age, weight, allergies, diet and weekly food budget), and "
            "NutriAI plans a week of affordable Kenyan meals around you, with a shopping list.\n\n"
            "If you didn't sign up for NutriAI, ignore this email and no account will be used.\n\n"
            "NutriAI")
    page = _page(f"Welcome, {first}! Confirm your email", [
        "Please confirm your email address to finish making your NutriAI account.",
        "Then fill in your health profile: age, weight, allergies, diet and weekly food budget. "
        "NutriAI plans a week of affordable Kenyan meals around you, with a shopping list.",
    ], ("Confirm my email", verify_url),
        "The link works for 24 hours. If you didn't sign up for NutriAI, ignore this email.")
    return send(email, "Confirm your email for NutriAI", text, page)


def _first(name):
    return name.split()[0] if name.split() else "there"


def send_login_alert(name, email, when, ip, device, reset_url):
    first = _first(name)
    text = (f"Hi {first},\n\n"
            "Someone just logged in to your NutriAI account.\n\n"
            f"When: {when}\nDevice: {device}\nIP address: {ip}\n\n"
            "If this was you, there's nothing to do.\n"
            "If it wasn't, someone else may know your password. Set a new one now, which also logs "
            f"everyone else out: {reset_url}\n\n"
            "NutriAI")
    details = (f"<strong>When:</strong> {html.escape(when)}<br><strong>Device:</strong> {html.escape(device)}"
               f"<br><strong>IP address:</strong> {html.escape(ip)}")
    page = _page("New log-in to your account", [
        f"Hi {html.escape(first)}, someone just logged in to your NutriAI account.",
        details,
        "If this was you, there's nothing to do. If it wasn't, someone else may know your password. "
        "Set a new one now; that also logs everyone else out.",
    ], ("It wasn't me: reset my password", reset_url))
    return send(email, "New log-in to your NutriAI account", text, page)


def send_password_reset(name, email, reset_url):
    first = _first(name)
    text = (f"Hi {first},\n\n"
            "Someone asked to reset the password for your NutriAI account. To choose a new one, open this link:\n\n"
            f"{reset_url}\n\n"
            "It works once, for one hour. If you didn't ask for this, ignore this email: your password stays as it is.\n\n"
            "NutriAI")
    page = _page("Set a new password", [
        f"Hi {html.escape(first)}, someone asked to reset the password for your NutriAI account.",
        "To choose a new one, use the button below. It works once, for one hour.",
    ], ("Set a new password", reset_url),
        "If you didn't ask for this, ignore this email: your password stays as it is.")
    return send(email, "Reset your NutriAI password", text, page)


def send_password_changed(name, email, when, reset_url):
    first = _first(name)
    text = (f"Hi {first},\n\n"
            f"The password for your NutriAI account was changed on {when}. "
            "Any other device that was logged in has been logged out.\n\n"
            f"If you didn't do this, reset your password straight away: {reset_url}\n\n"
            "NutriAI")
    page = _page("Your password was changed", [
        f"Hi {html.escape(first)}, the password for your NutriAI account was changed on {html.escape(when)}.",
        "Any other device that was logged in has been logged out.",
    ], ("It wasn't me: reset my password", reset_url),
        "If you changed it yourself, there's nothing to do.")
    return send(email, "Your NutriAI password was changed", text, page)


def describe_device(user_agent):
    """A short, readable description of a browser's User-Agent, e.g. "Chrome on Android"."""
    ua = user_agent or ""
    browser = next((name for key, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"),
                                           ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))
                    if key in ua), "A browser")
    system = next((name for key, name in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
                                          ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux"))
                   if key in ua), "an unknown device")
    return f"{browser} on {system}"
