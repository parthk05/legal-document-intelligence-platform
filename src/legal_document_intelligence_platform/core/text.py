"""Small text helpers shared by the fakes and the quote matcher."""

import re
import unicodedata

_SPLIT = re.compile(r"[\s.,;:!?()\[\]\"'“”‘’।]+")


def simple_tokens(text: str) -> list[str]:
    """Lowercased words, split on spaces and punctuation (including the Hindi full stop)."""
    return [token for token in _SPLIT.split(text.lower()) if token]


# --- Matching quotes against page text (used by the eval harness now, the verifier in P1.9) ---

_QUOTES = str.maketrans(
    {"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "‚": "'", "«": '"', "»": '"'}
)
_DASHES = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "−": "-"})
_LINE_BREAK_HYPHEN = re.compile(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)")
_SPACE = re.compile(r"\s+")
_DROP_FOR_LOOSE = re.compile(r"[\s\-]+")


def normalize_for_match(text: str) -> str:
    """Make two renderings of the same words comparable.

    Unicode NFKC (ligatures, full-width forms), straight quotes, one kind of dash, a word
    split across lines ("termi-\\nnation") joined, and all whitespace runs made one space.
    Case is kept: a quote must match the document's own letters.
    """
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES).translate(_DASHES)
    text = _LINE_BREAK_HYPHEN.sub("", text)
    return _SPACE.sub(" ", text).strip()


def quote_in_text(quote: str, page_text: str) -> bool:
    """True if `quote` appears in `page_text` after normalising both.

    Two passes. Strict first. If that fails, a loose pass ignores spaces and hyphens, which
    absorbs OCR and PDF habits such as dropped spaces or "well-\\nknown" read either way.
    The loose pass is still a substring test of the document's own characters, so an
    invented or paraphrased quote does not pass.
    """
    wanted = normalize_for_match(quote)
    if not wanted:
        return False
    haystack = normalize_for_match(page_text)
    if wanted in haystack:
        return True
    return _DROP_FOR_LOOSE.sub("", wanted) in _DROP_FOR_LOOSE.sub("", haystack)
