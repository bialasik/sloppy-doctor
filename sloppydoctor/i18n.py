"""Interface languages. The source text is English; other languages are {English: translation}.
The engine has its own copy of the texts that it needs, made from the same catalog."""
from .native import lib
from .polish import POLISH

LANGUAGES = {"en": "English", "pl": "Polski"}
CATALOGS = {"en": {}, "pl": POLISH}
_language = "en"


def language() -> str:
    return _language


def set_language(code: str):
    global _language
    _language = code if code in LANGUAGES else "en"
    lib.language(_language == "pl")


def tr(text: str, *args) -> str:
    """Translates `text` and fills in {0}, {1}... A "context|" prefix tells apart texts that are the
    same in English but not in other languages; it is never shown."""
    text = CATALOGS[_language].get(text) or text.rpartition("|")[2]
    return text.format(*args) if args else text
