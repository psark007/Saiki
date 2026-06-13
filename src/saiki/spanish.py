"""Spanish-specific NLP utilities for vocabulary extraction and card linting."""

from __future__ import annotations

import html
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable

# ── Regex patterns ─────────────────────────────────────────────────

SOUND_RE = re.compile(r"\[sound:[^\]]*\]")
MEDIA_RE = re.compile(r"\[\s*(?:sound|image|media):[^\]]*\]", re.IGNORECASE)
MEDIA_FILENAME_RE = re.compile(
    r"[^/\s]+\.(?:mp3|ogg|wav|m4a|flac|jpg|jpeg|png|gif|webp|mp4|webm)\b",
    re.IGNORECASE,
)
BR_RE = re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE)
DOUBLE_BR_RE = re.compile(
    r"<\s*br\s*/?\s*>\s*<\s*br\s*/?\s*>", re.IGNORECASE
)
HTML_TAG_RE = re.compile(r"<[^>]+>")
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
EMAIL_RE = re.compile(r"\S+@\S+\.\S+")
MULTI_WS_RE = re.compile(r"[ \t]+")
SPANISH_WORD_RE = re.compile(r"^[a-záéíóúüñ]+$", re.IGNORECASE)
BAD_TOKEN_TEXT_RE = re.compile(r"[\d_/@#\\|+*=<>~`^]")
LEMMA_PUNCT_RE = re.compile(r"[.,;:!?¿¡\"'()\[\]{}<>\-_/\\|`~@#$%^&*+=\d]")

_ENGLISH_PATTERNS: list[str] = [
    r"\bI\s+(?:am|have|had|will|would|could|should|was|were|did|do|don"
    r"|can|need|like|want|think|know|love|hate|see|hear|eat|drink"
    r"|go|come|take|give|make|say|tell|ask|get|put)\b",
    r"\byou\s+(?:are|have|had|will|would|could|should|were|did|do|don"
    r"|can|need|like|want|think|know|love|hate|see|hear)\b",
    r"\b(the|to|and|in|of|a|an|is|it|for|with|on|at|by|from|or|be|this|that)\b",
    r"\bsee you later\b",
    r"\bI love you\b",
    r"\bI want you\b",
    r"\bknowledge/understanding\b",
    r"\b(?:see|watch|read|write|speak|listen|learn|study|teach|explain)\s+"
    r"(?:you|him|her|it|us|them|me)\b",
]
ENGLISH_RE = re.compile("|".join(_ENGLISH_PATTERNS), re.IGNORECASE)

# ── Lemma corrections ──────────────────────────────────────────────

BUILTIN_LEMMA_CORRECTIONS: dict[str, str] = {
    "comar": "comer",
    "acabir": "acabar",
    "deliciós": "delicioso",
    "llover/llover": "llover",
}

PRIR_SURFACE_FORMS = {"pide", "pido", "piden", "pidiendo", "pedir"}


@dataclass(frozen=True)
class LemmaInfo:
    """A selected lemma plus audit metadata about how it was chosen."""

    lemma: str
    original_lemma: str
    surface: str
    status: str = "ok"

# ── Known card issues (exact substring → fix → explanation) ────────

KNOWN_CARD_ISSUES: list[tuple[str, str, str]] = [
    (
        "Tú sabes nada",
        "Tú no sabes nada.",
        "Missing negation 'no' before 'sabes'",
    ),
    (
        "Dulce sueños",
        "Dulces sueños.",
        "'Dulce' should agree in number with 'sueños'",
    ),
    (
        "Ella soña con viajar.",
        "Ella sueña con viajar.",
        "'Soña' → 'sueña' (present indicative of soñar)",
    ),
    (
        "Siento lastima",
        "Siento lástima",
        "'lastima' should be 'lástima' with accent",
    ),
    (
        "Tengo uno libro",
        "Tengo un libro",
        "'uno' → 'un' before singular masculine noun",
    ),
    (
        "Tengo veintiuno años",
        "Tengo veintiún años",
        "'veintiuno' → 'veintiún' before plural noun",
    ),
    (
        "Dile a tu madre que feliz cumpleaños",
        'Dile a tu madre: "Feliz cumpleaños."',
        "Missing colon/quotes or restructured phrasing",
    ),
    (
        "La pareja está en un bote observando a los peces nadan.",
        "La pareja está en un bote observando cómo nadan los peces.",
        "Missing 'cómo' or subordinating conjunction",
    ),
    (
        "Los perros pequeños le vuelven loca.",
        "Los perros pequeños la vuelven loca.",
        "'le' → 'la' (direct object, not indirect)",
    ),
]

# ── Regex-based suspicious patterns ────────────────────────────────
# (pattern, description, suggested_fix_or_None)

SUSPICIOUS_PATTERNS: list[tuple[str, str, str | None]] = [
    (
        r"AI-generated text-to-speech",
        "Metadata contamination: AI-generated TTS label in text field",
        None,
    ),
    (
        r"\bsabes\s+nada\b(?!.*\bno\b)",
        "Missing negation: 'sabes nada' without 'no'",
        "Add 'no' before 'sabes': 'No sabes nada.'",
    ),
    (
        r"\buno\s+(?:libro|coche|casa|perro|gato|hombre|mujer|niño"
        r"|amigo|día|año|mes|semana|minuto|segundo)\b",
        "'uno' instead of 'un' before masculine singular noun",
        "Replace 'uno' with 'un'",
    ),
    (
        r"\bveintiuno\s+(?:años|días|meses|semanas|horas|minutos|segundos)\b",
        "'veintiuno' instead of 'veintiún' before plural noun",
        "Replace 'veintiuno' with 'veintiún'",
    ),
    (
        r"observando\s+a\s+.*\bnadan\b",
        "Possible missing 'cómo' in 'observando cómo ...' construction",
        "Consider adding 'cómo': 'observando cómo ...'",
    ),
    (
        r"\ble\s+vuelve\w*\s+loc[ao]s?\b",
        "'le vuelve/vuelven loco/a' may need a direct object pronoun",
        "Replace 'le' with lo/la/los/las as appropriate",
    ),
    (
        r"\ble\s+vuelven\s+loc[ao]s?\b",
        "'le vuelven loco/a' may need a direct object pronoun",
        "Replace 'le' with lo/la/los/las as appropriate",
    ),
    (
        r"\bNecesito\s+[a-záéíóúüñ]{2,}\b(?!\s+(?:un|una|el|la|los"
        r"|las|al|del|mi|tu|su|nuestro))\s*$",
        "Missing article before the noun after 'Necesito'",
        None,
    ),
    (
        r"\bQu[ée]\s+es\s+la\s+respuesta\b",
        "'Qué es la respuesta' → 'Cuál es la respuesta'",
        "Replace 'Qué' with 'Cuál'",
    ),
    (
        r"\bpeludos?\s+animales?\b",
        "'peludo(s) animal(es)' → 'animal(es) peludo(s)' (adjective placement)",
        "Place adjective after noun",
    ),
    (
        r"\bhembras\s+y\s+varones\b",
        "'hembras y varones' — consider 'niños y niñas' or 'chicos y chicas'",
        None,
    ),
    (
        r"\bt[ií]o\s+alto\s+con\s+uniforme\b",
        "'tío alto con uniforme' — check intent (Spain slang vs 'hombre')",
        None,
    ),
    (
        r"\brepresentante\s+adulto\b",
        "'representante adulto' → 'adulto responsable'",
        "Consider 'adulto responsable'",
    ),
    (
        r"\bpropiedad\s+a\s+este\s+representante\b",
        "'propiedad a este representante' — unusual phrasing",
        "Consider revising wording",
    ),
]

CONTENT_POS = frozenset({"NOUN", "VERB", "ADJ", "ADV"})
FUNCTION_POS = frozenset(
    {"PRON", "ADP", "CCONJ", "SCONJ", "DET", "AUX", "PART", "INTJ"}
)

# ── Text cleaning ──────────────────────────────────────────────────


def _clean_single_field_part(text: str) -> str:
    """Clean one segment of an Anki field (no English-gloss filtering)."""
    text = BR_RE.sub(" ", text)
    text = HTML_TAG_RE.sub("", text)
    text = html.unescape(text)
    text = URL_RE.sub("", text)
    text = EMAIL_RE.sub("", text)
    return text.strip()


def _looks_like_english_gloss(text: str) -> bool:
    """Heuristic: does *text* read like an English gloss/translation?"""
    stripped = text.strip().strip("()[]（）【】")
    if not stripped:
        return True
    return bool(ENGLISH_RE.search(stripped))


def clean_anki_field_text(text: str) -> str:
    """Clean Anki field text for Spanish NLP.

    * Removes ``[sound:...]`` and ``[media:...]`` markers.
    * Splits on ``<br><br>`` to separate Spanish from English glosses.
    * Strips HTML tags and unescapes entities.
    * Removes URLs, emails.
    * Drops segments that look like English translations.
    * Normalises whitespace.
    * Preserves Spanish accents and meaningful content.
    """
    if not text:
        return ""

    text = SOUND_RE.sub("", text)
    text = MEDIA_RE.sub("", text)

    # Split on double <br> to isolate Spanish from glosses
    parts = DOUBLE_BR_RE.split(text)
    cleaned_parts: list[str] = []
    for i, part in enumerate(parts):
        cleaned = _clean_single_field_part(part)
        if not cleaned:
            continue
        if i > 0 and _looks_like_english_gloss(cleaned):
            continue
        cleaned_parts.append(cleaned)

    result = " ".join(cleaned_parts)
    result = MULTI_WS_RE.sub(" ", result).strip()
    return result


# ── Safe lemmatisation ─────────────────────────────────────────────


def load_lemma_corrections(path: str) -> dict[str, str]:
    """Load a ``bad<TAB>good`` TSV of manual lemma fixes."""
    corrections: dict[str, str] = {}
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 2:
                bad = parts[0].strip().lower()
                good = parts[1].strip().lower()
                if bad and good:
                    corrections[bad] = good
    return corrections


def load_bad_lemmas(path: str) -> set[str]:
    """Load a list of lemmas (one per line) to skip and report."""
    bad: set[str] = set()
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            lemma = line.strip()
            if lemma and not lemma.startswith("#"):
                bad.add(lemma.lower())
    return bad


def safe_spanish_lemma(
    token,
    extra_corrections: dict[str, str] | None = None,
) -> str:
    """Return only the selected lemma for callers that do not need metadata."""
    return safe_spanish_lemma_info(token, extra_corrections=extra_corrections).lemma


def safe_spanish_lemma_info(
    token,
    extra_corrections: dict[str, str] | None = None,
) -> LemmaInfo:
    """Return a safe Spanish lemma for a spaCy token.

    Falls back to ``token.text.lower()`` when the spaCy lemma is empty,
    multi-word, contains punctuation, or looks non-Spanish. Applies a
    built-in and optionally an external correction map, and records why
    fallback/correction happened.
    """
    manual = dict(BUILTIN_LEMMA_CORRECTIONS)
    if extra_corrections:
        manual.update({k.lower(): v.lower() for k, v in extra_corrections.items()})

    lemma = (token.lemma_ or "").strip().lower()
    surface = (token.text or "").strip().lower()

    # Manual correction map wins
    if lemma in manual:
        return LemmaInfo(
            manual[lemma],
            original_lemma=lemma,
            surface=surface,
            status=f"corrected:{lemma}->{manual[lemma]}",
        )

    # Empty or one-char fallback
    if not lemma or len(lemma) <= 1:
        return LemmaInfo(
            surface or lemma,
            original_lemma=lemma,
            surface=surface,
            status="fallback_empty_or_short_lemma",
        )

    # Multi-word lemma → suspicious spaCy output
    if " " in lemma:
        return LemmaInfo(
            surface,
            original_lemma=lemma,
            surface=surface,
            status="fallback_multi_word_lemma",
        )

    # Punctuation or digits in lemma → fall back
    if LEMMA_PUNCT_RE.search(lemma):
        return LemmaInfo(
            surface,
            original_lemma=lemma,
            surface=surface,
            status="fallback_bad_lemma_characters",
        )

    # Special case: "prir" might be spaCy failing on pedir forms
    if lemma == "prir":
        if surface in PRIR_SURFACE_FORMS:
            return LemmaInfo(
                "pedir",
                original_lemma=lemma,
                surface=surface,
                status="corrected:prir->pedir",
            )
        # otherwise return surface so it shows up in debug as suspicious
        return LemmaInfo(
            surface,
            original_lemma=lemma,
            surface=surface,
            status="suspicious_prir",
        )

    if not SPANISH_WORD_RE.match(lemma):
        return LemmaInfo(
            surface,
            original_lemma=lemma,
            surface=surface,
            status="fallback_non_spanish_lemma",
        )

    return LemmaInfo(lemma, original_lemma=lemma, surface=surface)


# ── Token filters ──────────────────────────────────────────────────


def spanish_content_filter(
    token,
    include_proper_nouns: bool = False,
) -> bool:
    """Return True for Spanish content words (NOUN, VERB, ADJ, ADV).

    Excludes punctuation, digits, symbols, URLs, emails, media
    filenames, and one-character junk.
    """
    text = (token.text or "").strip()
    if not text:
        return False
    if token.is_punct or token.is_space or token.is_digit:
        return False
    if token.is_currency:
        return False
    if token.like_url or token.like_email:
        return False
    if MEDIA_FILENAME_RE.search(text):
        return False
    if BAD_TOKEN_TEXT_RE.search(text):
        return False
    if len(text) <= 1 and text not in ("a", "y", "e", "o", "u", "él"):
        return False
    pos = getattr(token, "pos_", "") or ""
    if pos in CONTENT_POS:
        return True
    if include_proper_nouns and pos == "PROPN":
        return True
    return False


def spanish_function_word_filter(token) -> bool:
    """Return True for Spanish function words (PRON, ADP, CCONJ, …)."""
    text = (token.text or "").strip()
    if not text:
        return False
    if token.is_punct or token.is_space or token.like_url or token.like_email:
        return False
    if MEDIA_FILENAME_RE.search(text) or BAD_TOKEN_TEXT_RE.search(text):
        return False
    pos = getattr(token, "pos_", "") or ""
    return pos in FUNCTION_POS


# ── Suspicious-card detection ──────────────────────────────────────


def check_card_for_issues(text: str, cleaned: str) -> list[dict[str, Any]]:
    """Check a single card's text for suspicious patterns.

    Returns a list of issue dicts (normally 0 or 1 per card, but one
    card can match multiple patterns).
    """
    issues: list[dict[str, Any]] = []
    seen_reasons: set[str] = set()

    for bad_text, fix, explanation in KNOWN_CARD_ISSUES:
        if bad_text in text:
            if explanation not in seen_reasons:
                seen_reasons.add(explanation)
                issues.append({
                    "reason": explanation,
                    "suggested_fix": fix,
                })

    for pattern, description, fix in SUSPICIOUS_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            if description not in seen_reasons:
                seen_reasons.add(description)
                issues.append({
                    "reason": description,
                    "suggested_fix": fix or "",
                })

    # Check for English after <br><br>
    parts = DOUBLE_BR_RE.split(text)
    for part in parts[1:]:
        cleaned_part = _clean_single_field_part(part)
        if _looks_like_english_gloss(cleaned_part):
            desc = "English gloss after <br><br>"
            if desc not in seen_reasons:
                seen_reasons.add(desc)
                issues.append({"reason": desc, "suggested_fix": ""})

    # Check for missing final punctuation in full-sentence cards
    stripped_text = text.rstrip()
    if (
        stripped_text
        and not stripped_text.endswith((".", "!", "?", "…", '"', "'"))
        and stripped_text[0].isupper()
        and len(stripped_text.split()) >= 3
    ):
        desc = "Missing final punctuation for full-sentence card"
        if desc not in seen_reasons:
            seen_reasons.add(desc)
            issues.append({"reason": desc, "suggested_fix": ""})

    return issues


def lint_anki_cards(
    records: list[dict[str, Any]],
    verbose: bool = False,
) -> list[dict[str, Any]]:
    """Run all suspicious-card checks across parsed Anki records.

    When *verbose* is True every record is returned, not just those
    with issues.

    Returns a list of issue dicts with keys:
    ``source_line``, ``original_text``, ``cleaned_text``,
    ``reason``, ``suggested_fix``.
    """
    results: list[dict[str, Any]] = []
    for record in records:
        text = record.get("text", "")
        if not text:
            if verbose:
                results.append({
                    "source_line": record.get("line_number", ""),
                    "original_text": record.get("raw_line", ""),
                    "cleaned_text": "",
                    "reason": "empty field",
                    "suggested_fix": "",
                })
            continue
        cleaned = clean_anki_field_text(text)
        issues = check_card_for_issues(text, cleaned)
        if verbose or issues:
            if issues:
                combined_reason = "; ".join(
                    sorted({i["reason"] for i in issues})
                )
                suggested = ""
                for i in issues:
                    if i.get("suggested_fix"):
                        suggested = i["suggested_fix"]
                        break
            else:
                combined_reason = ""
                suggested = ""
            results.append({
                "source_line": record.get("line_number", ""),
                "original_text": record.get("raw_line", text),
                "cleaned_text": cleaned,
                "reason": combined_reason,
                "suggested_fix": suggested,
            })

    return results


# ── Detailed extraction helpers ─────────────────────────────────────


def extract_detailed_counts(
    texts: list[dict[str, Any]],
    nlp,
    token_filter: Callable,
    lemma_fn: Callable,
    max_examples: int = 3,
    clean: bool = True,
) -> dict[str, dict[str, Any]]:
    """Build detailed per-lemma statistics from a list of ``{text, line_number}`` records.

    When *clean* is False the raw text is passed to the NLP pipeline
    without going through ``clean_anki_field_text``.

    Returns ::

        {lemma: {"count": int,
                 "pos_counts": {POS: int, …},
                 "surface_forms": [str, …],
                 "example_sentences": [str, …],
                 "source_lines": [str, …]}}
    """
    stats: dict[str, dict[str, Any]] = {}

    for record in texts:
        raw = record.get("text", "")
        line_number = record.get("line_number", 0)
        if not raw:
            continue
        txt = clean_anki_field_text(raw) if clean else raw.strip()
        if not txt:
            continue

        doc = nlp(txt)
        for token in doc:
            if not token_filter(token):
                continue
            lemma_value = lemma_fn(token)
            if lemma_value is None:
                continue
            if isinstance(lemma_value, LemmaInfo):
                lemma = lemma_value.lemma
                original_lemma = lemma_value.original_lemma
                lemma_status = lemma_value.status
            else:
                lemma = str(lemma_value)
                original_lemma = (getattr(token, "lemma_", "") or "").strip().lower()
                lemma_status = "ok"
            if not lemma:
                continue

            if lemma not in stats:
                stats[lemma] = {
                    "count": 0,
                    "pos_counts": defaultdict(int),
                    "surface_forms": set(),
                    "original_lemmas": set(),
                    "lemma_statuses": defaultdict(int),
                    "example_sentences": [],
                    "source_lines": [],
                }

            s = stats[lemma]
            s["count"] += 1
            s["pos_counts"][token.pos_] += 1
            s["surface_forms"].add(token.text.lower())
            if original_lemma:
                s["original_lemmas"].add(original_lemma)
            s["lemma_statuses"][lemma_status] += 1
            if len(s["example_sentences"]) < max_examples:
                sent_text = txt
                if sent_text not in s["example_sentences"]:
                    s["example_sentences"].append(sent_text)
            if line_number:
                s["source_lines"].append(str(line_number))

    # Convert defaultdicts/sets to plain types for serialisation
    for lemma, s in stats.items():
        s["pos_counts"] = dict(s["pos_counts"])
        s["surface_forms"] = sorted(s["surface_forms"])
        s["original_lemmas"] = sorted(s.get("original_lemmas", []))
        s["lemma_statuses"] = dict(s.get("lemma_statuses", {}))
        s["source_lines"] = list(dict.fromkeys(s["source_lines"]))  # dedup, preserve order

    return stats


# ── Output helpers ─────────────────────────────────────────────────


def write_debug_tsv(
    stats: dict[str, dict[str, Any]],
    path: str,
    bad_lemmas: set[str] | None = None,
    min_freq: int = 0,
) -> None:
    """Write a debug TSV with columns::

        lemma   count  pos_counts  top_surface_forms  example_sentences  source_lines

    Appends a special line per lemma in *bad_lemmas* with an
    ``(EXCLUDED)`` marker.  When *min_freq* > 0 only lemmas with
    count >= min_freq are included.
    """
    import os

    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)

    bad = bad_lemmas or set()

    with open(path, "w", encoding="utf-8") as fh:
        fh.write(
            "lemma\tcount\tpos_counts\ttop_surface_forms"
            "\texample_sentences\tsource_lines\toriginal_lemmas"
            "\tlemma_statuses\tstatus\n"
        )
        sorted_lemmas = sorted(stats.items(), key=lambda x: (-x[1]["count"], x[0]))
        for lemma, s in sorted_lemmas:
            if min_freq > 0 and s["count"] < min_freq:
                continue
            pos_counts_str = ", ".join(
                f"{pos}:{cnt}"
                for pos, cnt in sorted(
                    s["pos_counts"].items(), key=lambda x: -x[1]
                )
            )
            surfaces_str = ", ".join(s["surface_forms"])
            examples_str = "; ".join(s["example_sentences"])
            lines_str = ", ".join(s["source_lines"])
            original_lemmas_str = ", ".join(s.get("original_lemmas", []))
            lemma_statuses_str = ", ".join(
                f"{status}:{cnt}"
                for status, cnt in sorted(
                    s.get("lemma_statuses", {}).items(),
                    key=lambda x: (-x[1], x[0]),
                )
            )

            status = "EXCLUDED" if lemma in bad else ""
            fh.write(
                f"{lemma}\t{s['count']}\t{pos_counts_str}\t{surfaces_str}"
                f"\t{examples_str}\t{lines_str}\t{original_lemmas_str}"
                f"\t{lemma_statuses_str}\t{status}\n"
            )


def write_suspicious_tokens(
    stats: dict[str, dict[str, Any]],
    path: str,
    bad_lemmas: set[str] | None = None,
) -> None:
    """Write a file of suspicious lemmas (multi-word, punctuation, etc.)

    Any lemma that was corrected, fell back from a suspicious spaCy lemma,
    or appears in the user blocklist is listed here.
    """
    import os

    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    bad = bad_lemmas or set()

    with open(path, "w", encoding="utf-8") as fh:
        fh.write("lemma\tcount\tsurface_forms\toriginal_lemmas\tnote\n")
        fh.write(
            "# Lemmas that required correction or fallback are listed here\n"
        )
        for lemma, s in sorted(stats.items(), key=lambda x: (-x[1]["count"], x[0])):
            statuses = {
                status: count
                for status, count in s.get("lemma_statuses", {}).items()
                if status != "ok"
            }
            if lemma in bad:
                statuses["blocked_bad_lemma"] = s["count"]
            if not statuses:
                continue
            surfaces_str = ", ".join(s["surface_forms"])
            originals_str = ", ".join(s.get("original_lemmas", []))
            note = ", ".join(
                f"{status}:{count}"
                for status, count in sorted(statuses.items())
            )
            fh.write(
                f"{lemma}\t{s['count']}\t{surfaces_str}"
                f"\t{originals_str}\t{note}\n"
            )
