"""Application messages use English source strings and standard gettext catalogs."""
import gettext
import os
from pathlib import Path

DOMAIN = "ai-workspace"
LOCALEDIR = Path(__file__).resolve().parent / "locale"


def detect_language(env=None):
    """Follow the gettext preference list, including regional locale variants."""
    env = os.environ if env is None else env
    for key in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = env.get(key, "").strip()
        if not value:
            continue
        for locale in value.split(":"):
            language = locale.strip().lower().replace("-", "_").split("_", 1)[0]
            language = language.split(".", 1)[0].split("@", 1)[0]
            if language in ("c", "posix", "en"):
                return "en"
            if language == "fr":
                return "fr"
        break
    return "en"


LANGUAGE = detect_language()
_ = gettext.translation(DOMAIN, localedir=LOCALEDIR, languages=[LANGUAGE, "C"], fallback=True).gettext


def setup_cli():
    """Keep argparse and GTK subprocesses in sync without changing the system locale."""
    os.environ["LANGUAGE"] = LANGUAGE
    gettext.bindtextdomain(DOMAIN, str(LOCALEDIR))
    gettext.textdomain(DOMAIN)
