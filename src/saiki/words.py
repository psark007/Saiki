"""Extract and compare language-learning vocabulary."""

from __future__ import annotations

import html
import os
from collections import Counter, defaultdict

import regex as re
from typing import Any, Callable

from .ankiconnect import anki_request
from .anki_tsv import parse_anki_tsv
from .config import Config
from .text import extract_first_visible_line, extract_visible_text, normalize_word_key

ACCENT_MAP = str.maketrans("áéíóúüñÁÉÍÓÚÜÑ", "aeiouunAEIOUUN")

JAPANESE_CHAR_RE = re.compile(r"[\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Han}ー]+")
JAPANESE_PARTICLES = {
    "は", "が", "を", "に", "へ", "で", "と", "や", "も", "から", "まで", "より", "ば", "なら",
    "の", "ね", "よ", "ぞ", "ぜ", "さ", "わ", "か", "な", "って", "とき", "ってば", "けど", "けれど",
    "しかし", "でも", "ながら", "ほど", "し", "もの", "こと", "ところ", "よう", "らしい", "られる",
}
JAPANESE_GRAMMAR_EXCLUDE = {
    "て", "た", "ます", "れる", "てる", "ぬ", "ん", "しまう", "いる", "ない", "なる", "ある", "だ", "です",
}
JAPANESE_ALLOWED_POS = {"NOUN", "PROPN", "VERB", "ADJ"}
SPANISH_ALLOWED_POS = {"NOUN", "VERB", "ADJ", "ADV"}
FIELD_SECTION_CHOICES = {"all", "first"}

SOUND_RE = re.compile(r"\[sound:[^\]]*\]")
MEDIA_RE = re.compile(r"\[\s*(?:sound|image|media):[^\]]*\]", re.IGNORECASE)
BR_RE = re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE)
DOUBLE_BR_RE = re.compile(
    r"<\s*br\s*/?\s*>\s*<\s*br\s*/?\s*>", re.IGNORECASE
)
HTML_TAG_RE = re.compile(r"<[^>]+>")
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
EMAIL_RE = re.compile(r"\S+@\S+\.\S+")
MULTI_WS_RE = re.compile(r"[ \t]+")

def build_query_from_decks(decks: list[str]) -> str:
    """Build an Anki search query that matches any configured deck."""
    return " OR ".join(f'deck:"{d}"' for d in decks)


def _clean_single_field_part(text: str) -> str:
    """Clean one segment of an Anki field before NLP."""
    text = BR_RE.sub(" ", text)
    text = HTML_TAG_RE.sub("", text)
    text = html.unescape(text)
    text = URL_RE.sub("", text)
    text = EMAIL_RE.sub("", text)
    return text.strip()


def clean_anki_field_text(text: str | None, field_section: str = "all") -> str:
    """Clean Anki field text before NLP.

    Removes media markers, strips HTML/URLs/emails, normalizes spaces, and can
    optionally keep only the first blank-line-separated field section.
    """
    if not text:
        return ""
    if field_section not in FIELD_SECTION_CHOICES:
        raise ValueError(
            f"field_section must be one of {sorted(FIELD_SECTION_CHOICES)}, "
            f"got {field_section!r}"
        )

    text = SOUND_RE.sub("", text)
    text = MEDIA_RE.sub("", text)

    parts = DOUBLE_BR_RE.split(text)
    if field_section == "first":
        parts = parts[:1]

    cleaned_parts: list[str] = []
    for part in parts:
        cleaned = _clean_single_field_part(part)
        if not cleaned:
            continue
        cleaned_parts.append(cleaned)

    result = " ".join(cleaned_parts)
    return MULTI_WS_RE.sub(" ", result).strip()


def japanese_filter(token) -> bool:
    """Return whether a spaCy token is useful Japanese vocabulary.

    The filter is intentionally conservative: it keeps content words and drops
    common particles, helper grammar, stop words, URLs, and obvious HTML debris.
    """
    text = (token.text or "").strip()
    lemma = (token.lemma_ or "").strip()
    if not text or not JAPANESE_CHAR_RE.fullmatch(text):
        return False
    if lemma in JAPANESE_GRAMMAR_EXCLUDE or text in JAPANESE_PARTICLES:
        return False
    if getattr(token, "pos_", None) not in JAPANESE_ALLOWED_POS:
        return False
    if getattr(token, "is_stop", False) or getattr(token, "like_url", False) or getattr(token, "like_email", False):
        return False
    if any(c in text for c in "<>=/\\:&%"):
        return False
    return text not in {"ruby", "rt", "div", "br", "nbsp", "href", "strong", "a"}


def spanish_filter(token) -> bool:
    """Return whether a spaCy token is useful Spanish vocabulary."""
    if not bool(getattr(token, "is_alpha", False)):
        return False
    if bool(getattr(token, "is_stop", False)):
        return False
    if bool(getattr(token, "like_url", False)) or bool(getattr(token, "like_email", False)):
        return False
    return getattr(token, "pos_", None) in SPANISH_ALLOWED_POS


def spanish_format(token) -> str:
    """Normalize a Spanish token to its lowercase lemma."""
    return (token.lemma_ or token.text or "").lower().strip()


def japanese_format(token) -> str:
    """Format a Japanese token as lemma plus surface form when they differ."""
    lemma = (token.lemma_ or "").strip()
    surface = (token.text or "").strip()
    if lemma and surface and lemma != surface:
        return f"{lemma} ({surface})"
    return lemma or surface


LANGUAGE_PROFILES = {
    "spanish": {"token_filter": spanish_filter, "output_format": spanish_format},
    "japanese": {"token_filter": japanese_filter, "output_format": japanese_format},
}


def load_spacy_model(model_name: str):
    """Load a spaCy model with installation-oriented error messages."""
    try:
        import spacy  # type: ignore
    except Exception as e:
        raise RuntimeError("Failed to import spaCy. Use a Python version supported by spaCy.") from e
    try:
        return spacy.load(model_name)
    except Exception as e:
        raise RuntimeError(f"Failed to load spaCy model '{model_name}'. Try: python -m spacy download {model_name}") from e


def get_notes(query: str, config: Config, request: Callable = anki_request) -> list[dict]:
    """Fetch Anki note details matching a search query."""
    note_ids = request("findNotes", url=config.anki_connect_url, query=query) or []
    if not note_ids:
        return []
    return request("notesInfo", url=config.anki_connect_url, notes=note_ids) or []


def extract_counts(
    notes: list[dict],
    field_name: str,
    nlp,
    token_filter: Callable,
    output_format: Callable,
    use_full_field: bool,
) -> Counter:
    """Count formatted vocabulary items across Anki notes."""
    counter: Counter = Counter()
    for note in notes:
        fields = note.get("fields", {}) or {}
        raw_val = (fields.get(field_name, {}) or {}).get("value", "") or ""
        text = extract_visible_text(raw_val) if use_full_field else extract_first_visible_line(raw_val)
        if not text:
            continue
        for token in nlp(text):
            if token_filter(token):
                key = output_format(token)
                if key:
                    counter[key] += 1
    return counter


def write_counts(counter: Counter, out_path: str, min_freq: int) -> int:
    """Write a sorted ``word frequency`` list and return the number of rows."""
    items = [(w, c) for (w, c) in counter.items() if c >= min_freq]
    items.sort(key=lambda x: (-x[1], x[0]))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        for word, freq in items:
            f.write(f"{word} {freq}\n")
    return len(items)


def read_word_file(path: str) -> set[str]:
    """Read a ``word frequency`` file into normalized word keys."""
    words: set[str] = set()
    with open(os.path.expanduser(path), "r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            word = stripped.rsplit(" ", 1)[0]
            words.add(normalize_word_key(word))
    return words


def compare_word_files(source_path: str, known_path: str) -> list[str]:
    """Return source rows whose normalized word is not in the known list."""
    known = read_word_file(known_path)
    new_words: list[str] = []
    with open(os.path.expanduser(source_path), "r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            word = stripped.rsplit(" ", 1)[0]
            if normalize_word_key(word) not in known:
                new_words.append(stripped)
    return new_words


def extract_words(
    config: Config,
    lang: str,
    query: str | None = None,
    decks: list[str] | None = None,
    field: str | None = None,
    min_freq: int = 2,
    outdir: str | None = None,
    out: str | None = None,
    full_field: bool = False,
    spacy_model: str | None = None,
    request: Callable = anki_request,
) -> dict[str, object]:
    """Extract frequent vocabulary from configured Anki cards.

    The function accepts explicit query/deck/field overrides for CLI use, but
    defaults to the selected language config. Its dictionary return value keeps
    the CLI output simple and gives tests stable fields to assert against.
    """
    language_bucket = config.language_name(lang)
    profile = LANGUAGE_PROFILES[language_bucket]
    search_query = query or build_query_from_decks(decks or config.decks_for(lang))
    out_dir = os.path.expanduser(outdir) if outdir else os.path.join(config.word_output_root, language_bucket)
    out_path = os.path.expanduser(out) if out else os.path.join(out_dir, f"words_{lang}.txt")
    model_name = spacy_model or str(config.language(lang).get("word_model"))
    nlp = load_spacy_model(model_name)
    notes = get_notes(search_query, config, request=request)
    if notes:
        fields0 = (notes[0].get("fields", {}) or {})
        field_name = field or config.field_for(lang)
        if field_name not in fields0:
            raise RuntimeError(f"Field '{field_name}' not found. Available fields: {list(fields0.keys())}")
    else:
        field_name = field or config.field_for(lang)
    counter = extract_counts(notes, field_name, nlp, profile["token_filter"], profile["output_format"], full_field)
    written = write_counts(counter, out_path, min_freq)
    return {"query": search_query, "notes": len(notes), "unique": len(counter), "written": written, "out": out_path}


def extract_detailed_counts(
    texts: list[dict[str, Any]],
    nlp,
    token_filter: Callable,
    output_format: Callable,
    max_examples: int = 3,
    clean: bool = True,
    field_section: str = "all",
) -> dict[str, dict[str, Any]]:
    """Build detailed per-entry statistics from parsed TSV records."""
    stats: dict[str, dict[str, Any]] = {}

    for record in texts:
        raw = record.get("text", "")
        line_number = record.get("line_number", 0)
        if not raw:
            continue
        text = clean_anki_field_text(raw, field_section=field_section) if clean else raw.strip()
        if not text:
            continue

        for token in nlp(text):
            if not token_filter(token):
                continue
            key = str(output_format(token)).strip()
            if not key:
                continue

            if key not in stats:
                stats[key] = {
                    "count": 0,
                    "pos_counts": defaultdict(int),
                    "surface_forms": set(),
                    "original_lemmas": set(),
                    "example_sentences": [],
                    "source_lines": [],
                }

            item = stats[key]
            item["count"] += 1
            item["pos_counts"][getattr(token, "pos_", "") or ""] += 1
            item["surface_forms"].add((getattr(token, "text", "") or "").lower())
            original_lemma = (getattr(token, "lemma_", "") or "").strip().lower()
            if original_lemma:
                item["original_lemmas"].add(original_lemma)
            if len(item["example_sentences"]) < max_examples and text not in item["example_sentences"]:
                item["example_sentences"].append(text)
            if line_number:
                item["source_lines"].append(str(line_number))

    for item in stats.values():
        item["pos_counts"] = dict(item["pos_counts"])
        item["surface_forms"] = sorted(item["surface_forms"])
        item["original_lemmas"] = sorted(item["original_lemmas"])
        item["source_lines"] = list(dict.fromkeys(item["source_lines"]))

    return stats


def write_debug_tsv(
    stats: dict[str, dict[str, Any]],
    path: str,
    min_freq: int = 0,
) -> None:
    """Write a debug TSV for detailed extraction statistics."""
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)

    with open(path, "w", encoding="utf-8") as fh:
        fh.write(
            "entry\tcount\tpos_counts\ttop_surface_forms"
            "\texample_sentences\tsource_lines\toriginal_lemmas\n"
        )
        sorted_entries = sorted(stats.items(), key=lambda x: (-x[1]["count"], x[0]))
        for entry, item in sorted_entries:
            if min_freq > 0 and item["count"] < min_freq:
                continue
            pos_counts = ", ".join(
                f"{pos}:{count}"
                for pos, count in sorted(
                    item["pos_counts"].items(), key=lambda x: -x[1]
                )
                if pos
            )
            surfaces = ", ".join(item["surface_forms"])
            examples = "; ".join(item["example_sentences"])
            lines = ", ".join(item["source_lines"])
            original_lemmas = ", ".join(item.get("original_lemmas", []))
            fh.write(
                f"{entry}\t{item['count']}\t{pos_counts}\t{surfaces}"
                f"\t{examples}\t{lines}\t{original_lemmas}\n"
            )


def _write_content_words(
    stats: dict[str, dict[str, Any]],
    path: str,
    min_freq: int,
) -> int:
    """Write a sorted ``entry count`` file from detailed stats."""
    items = [
        (entry, data["count"])
        for entry, data in stats.items()
        if data["count"] >= min_freq
    ]
    items.sort(key=lambda x: (-x[1], x[0]))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for word, freq in items:
            f.write(f"{word} {freq}\n")
    return len(items)


def extract_words_from_file(
    config: Config,
    lang: str,
    input_path: str,
    field_index: int = 2,
    min_freq: int = 2,
    outdir: str | None = None,
    out: str | None = None,
    debug: str | None = None,
    spacy_model: str | None = None,
    debug_min_freq: int = 0,
    no_clean: bool = False,
    field_section: str = "all",
) -> dict[str, Any]:
    """Extract frequent vocabulary from an Anki TSV export file.

    Parameters
    ----------
    config:
        Saiki configuration.
    lang:
        Language code (e.g. ``"es"`` or ``"jp"``).
    input_path:
        Path to the Anki TSV export file.
    field_index:
        1-based column index of the text field (default 2).
    min_freq:
        Minimum frequency to include in output.
    outdir:
        Output directory (defaults to config word output root).
    out:
        Output filename or path for content words.
    debug:
        Path for the debug TSV.
    spacy_model:
        SpaCy model name override.
    field_section:
        Which blank-line-separated field section to mine when cleaning:
        ``"all"`` or ``"first"``.

    Returns
    -------
    A dict with keys ``records``, ``stats``, ``written``, ``out``, and
    optional debug/supporting output paths.
    """
    language_bucket = config.language_name(lang)
    profile = LANGUAGE_PROFILES[language_bucket]
    out_dir = os.path.expanduser(outdir) if outdir else os.path.join(config.word_output_root, language_bucket)
    out_path = os.path.expanduser(out) if out else os.path.join(out_dir, f"words_{lang}_content.txt")
    model_name = spacy_model or str(config.language(lang).get("word_model"))
    nlp = load_spacy_model(model_name)

    records = parse_anki_tsv(
        input_path,
        field_index=field_index,
    )
    if not records:
        return {"records": 0, "stats": {}, "written": 0, "out": out_path}

    stats = extract_detailed_counts(
        records, nlp, profile["token_filter"], profile["output_format"],
        clean=not no_clean,
        field_section=field_section,
    )

    written = _write_content_words(stats, out_path, min_freq)

    result: dict[str, Any] = {
        "records": len(records),
        "stats": stats,
        "written": written,
        "out": out_path,
    }

    # Debug output
    if debug:
        debug_path = os.path.expanduser(debug)
        write_debug_tsv(stats, debug_path, min_freq=debug_min_freq)
        result["debug"] = debug_path

    return result


def normalize_word_for_comparison(word: str) -> str:
    """Normalise a word for file-comparison: lowercase, strip accents."""
    return word.lower().translate(ACCENT_MAP)


def read_word_file_normalized(path: str) -> dict[str, set[str]]:
    """Read a word-frequency file returning ``{normalised: {display_forms}}``.

    Also returns a flat set of normalised forms.
    """
    display_map: dict[str, set[str]] = {}
    with open(os.path.expanduser(path), "r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            word = stripped.rsplit(" ", 1)[0]
            key = normalize_word_for_comparison(word)
            display_map.setdefault(key, set()).add(word)
    return display_map


def compare_word_lists(
    deck_words_path: str,
    target_words_path: str,
    output_path: str | None = None,
    min_frequency: int = 0,
    seen_output_path: str | None = None,
) -> dict[str, Any]:
    """Compare a deck word list against a target vocabulary list.

    Parameters
    ----------
    deck_words_path:
        Path to the deck's extracted word list (``lemma count`` format).
    target_words_path:
        Path to the target vocabulary list (same format).
    output_path:
        If given, write missing-from-deck words here.
    min_frequency:
        Only consider deck words with frequency >= this value.
    seen_output_path:
        If given, write seen-in-deck words here.

    Returns
    -------
    ``{"missing": [str], "seen": [str], "total_missing": int}``
    """
    # Read target words
    target_map = read_word_file_normalized(target_words_path)
    target_keys = set(target_map.keys())

    # Read deck words, optionally filtering by frequency
    deck_map: dict[str, set[str]] = {}
    with open(os.path.expanduser(deck_words_path), "r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped:
                continue
            parts = stripped.rsplit(" ", 1)
            word = parts[0]
            freq = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
            if freq < min_frequency:
                continue
            key = normalize_word_for_comparison(word)
            deck_map.setdefault(key, set()).add(word)
    deck_keys = set(deck_map.keys())

    missing_keys = target_keys - deck_keys
    seen_keys = target_keys & deck_keys

    missing_entries: list[str] = []
    for key in sorted(missing_keys):
        for display in sorted(target_map[key]):
            missing_entries.append(display)

    seen_entries: list[str] = []
    for key in sorted(seen_keys):
        for display in sorted(target_map[key]):
            seen_entries.append(display)

    if output_path:
        out = os.path.expanduser(output_path)
        os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            for entry in missing_entries:
                fh.write(f"{entry}\n")

    if seen_output_path:
        seen_out = os.path.expanduser(seen_output_path)
        os.makedirs(os.path.dirname(os.path.abspath(seen_out)) or ".", exist_ok=True)
        with open(seen_out, "w", encoding="utf-8") as fh:
            for entry in seen_entries:
                fh.write(f"{entry}\n")

    return {
        "missing": missing_entries,
        "seen": seen_entries,
        "total_missing": len(missing_entries),
    }
