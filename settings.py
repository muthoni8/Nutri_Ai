"""Settings from environment variables, or from a .env file in the project folder
(git ignores it, so keys and passwords never reach GitHub). See .env.example."""
import os

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")


def dotenv():
    """KEY=value lines from .env. Read each time, so a changed file is picked up without a restart."""
    values = {}
    if os.path.exists(_PATH):
        for line in open(_PATH, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def setting(name, default=None):
    """An environment variable if set, else the value in .env, else `default`."""
    return os.environ.get(name) or dotenv().get(name) or default
