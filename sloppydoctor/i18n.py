"""Interface languages. The source text is English; other languages are {English: translation}."""
from .polish import POLISH

LANGUAGES = {"en": "English", "pl": "Polski"}
CATALOGS = {"en": {}, "pl": POLISH}
_OLD_LABELS = {polish: english for english, polish in POLISH.items()}
_language = "en"


def language() -> str:
    return _language


def set_language(code: str):
    global _language
    _language = code if code in LANGUAGES else "en"


def tr(text: str, *args) -> str:
    """Translates `text` and fills in {0}, {1}... A "context|" prefix tells apart texts that are the
    same in English but not in other languages; it is never shown."""
    text = CATALOGS[_language].get(text) or text.rpartition("|")[2]
    return text.format(*args) if args else text


def tr_label(label: str) -> str:
    """Scan labels are saved in English. Scans made before version 1.0 have Polish ones."""
    return tr(_OLD_LABELS.get(label, label))
