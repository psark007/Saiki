"""Parse Anki TSV export files.

Anki exports are tab-separated files with ``#`` header lines describing
the separator, HTML mode, and tag column. This module parses those
headers and extracts structured records.
"""

from __future__ import annotations

import csv
from typing import Any

SEPARATOR_ALIASES = {
    "tab": "\t",
    "space": " ",
    "comma": ",",
    "semicolon": ";",
}


def _resolve_separator(raw: str) -> str:
    """Map Anki separator names to actual delimiter characters."""
    return SEPARATOR_ALIASES.get(raw.strip().lower(), raw.strip())


def parse_anki_headers(path: str) -> dict[str, Any]:
    """Read ``#`` -prefixed metadata lines from an Anki export file.

    Stops at the first non-header line. Returns a dict with optional keys
    ``separator``, ``html``, and ``tags_column``.
    """
    info: dict[str, Any] = {}
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n\r")
            if not line.startswith("#"):
                break
            if line.startswith("#separator:"):
                raw = line[len("#separator:"):].strip()
                info["separator"] = _resolve_separator(raw)
            elif line.startswith("#html:"):
                info["html"] = line[len("#html:"):].strip().lower() == "true"
            elif line.startswith("#tags column:"):
                info["tags_column"] = line[len("#tags column:"):].strip()
    return info


def parse_anki_tsv(
    path: str,
    field_index: int = 2,
    include_tags: bool = False,
) -> list[dict[str, Any]]:
    """Parse an Anki TSV export file into structured records.

    Parameters
    ----------
    path:
        Path to the Anki TSV export file.
    field_index:
        1-based column index of the target text field (default 2).
    include_tags:
        Whether to include the tags column in output records.

    Returns
    -------
    A list of record dicts with keys:
    ``text``, ``tags`` (if *include_tags* is True), ``line_number``,
    and ``raw_line``.

    Leading header lines (``#``-prefixed) are skipped.  The actual separator
    is detected from ``#separator:`` and defaults to tab.
    """
    if field_index < 1:
        raise ValueError(f"field_index must be 1-based and >= 1, got {field_index}")

    header = parse_anki_headers(path)
    separator = header.get("separator", "\t")

    records: list[dict[str, Any]] = []
    col_idx = field_index - 1  # convert to 0-based

    tags_column: int | None = None
    if include_tags and "tags_column" in header:
        try:
            tags_column = int(header["tags_column"]) - 1
        except ValueError as exc:
            raise ValueError(
                f"Invalid #tags column value: {header['tags_column']!r}"
            ) from exc
        if tags_column < 0:
            raise ValueError(
                f"#tags column must be 1-based and >= 1, got {header['tags_column']!r}"
            )

    with open(path, "r", encoding="utf-8") as fh:
        reader = csv.reader(fh, delimiter=separator)
        line_number = 0
        in_headers = True
        for row in reader:
            line_number += 1
            # skip header rows and completely empty rows
            if not row:
                continue
            if in_headers and row[0].startswith("#"):
                continue
            in_headers = False

            if col_idx >= len(row):
                raise ValueError(
                    f"Line {line_number}: field index {field_index} not found "
                    f"in row with {len(row)} column(s)"
                )

            text = row[col_idx].strip()
            record: dict[str, Any] = {
                "text": text,
                "line_number": line_number,
                "raw_line": separator.join(row),
            }
            if include_tags and tags_column is not None:
                record["tags"] = (
                    row[tags_column].strip() if tags_column < len(row) else ""
                )
            records.append(record)

    return records
