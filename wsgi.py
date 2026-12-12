"""Entry point for a production web server, e.g. `gunicorn wsgi:app` (Linux hosts) or
`waitress-serve --listen=*:8000 wsgi:app` (also works on Windows). Debug mode stays off.
See "Putting it online" in the README."""
from app import app  # noqa: F401
