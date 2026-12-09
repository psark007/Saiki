"""Review local subtitles and turn selected cues into audio sentence cards."""

from __future__ import annotations

import csv
import hashlib
import html
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Callable

from .ankiconnect import anki_request
from .config import Config
from .importer import ImportResult, require_command
from .text import extract_visible_text


COLUMNS = ["status", "video", "start", "end", "sentence"]
STATUSES = {"pending", "keep", "skip", "imported"}
BITMAP_SUBTITLE_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}


def list_tracks(video: str) -> list[dict]:
    """Return stream metadata with zero-based indexes within each track type."""
    require_command("ffprobe")
    source = Path(video).expanduser().resolve(strict=True)
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(source)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    tracks, counts = [], {}
    for stream in json.loads(result.stdout).get("streams", []):
        kind = stream.get("codec_type")
        if kind not in {"audio", "subtitle", "video"}:
            continue
        index = counts.get(kind, 0)
        counts[kind] = index + 1
        tags = {key.lower(): value for key, value in stream.get("tags", {}).items()}
        disposition = stream.get("disposition", {})
        tracks.append(dict(type=kind, index=index, stream_index=stream["index"],
                           codec=stream.get("codec_name", "unknown"),
                           language=tags.get("language", "und"), title=tags.get("title", ""),
                           default=bool(disposition.get("default")),
                           forced=bool(disposition.get("forced"))))
    return tracks


def extract_subtitles(video: str, subtitle_stream: int, output: str) -> None:
    """Decode one embedded text subtitle track into a standalone subtitle file."""
    if subtitle_stream < 0:
        raise ValueError("Subtitle stream must be >= 0")
    source = Path(video).expanduser().resolve(strict=True)
    target = Path(output).expanduser().resolve()
    codecs = {".srt": "srt", ".ass": "ass", ".vtt": "webvtt"}
    codec = codecs.get(target.suffix.lower())
    if codec is None:
        raise ValueError("Subtitle output must end in .srt, .ass, or .vtt")
    if target.exists():
        raise ValueError(f"Subtitle output already exists: {target}")
    tracks = [t for t in list_tracks(str(source)) if t["type"] == "subtitle"]
    if subtitle_stream >= len(tracks):
        raise ValueError(f"Subtitle track {subtitle_stream} not found; video has {len(tracks)} subtitle tracks. "
                         "Run 'saiki video tracks' to list them.")
    if tracks[subtitle_stream]["codec"] in BITMAP_SUBTITLE_CODECS:
        raise ValueError("This track contains subtitle images (PGS/VobSub), not text. "
                         "Convert it to text with OCR first, then use --subs with the resulting SRT.")
    require_command("ffmpeg")
    target.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-n", "-i", str(source),
         "-map", f"0:s:{subtitle_stream}", "-c:s", codec, str(target)],
        check=True, capture_output=True,
    )


def read_review(path: str) -> list[dict]:
    with Path(path).expanduser().open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if reader.fieldnames != COLUMNS:
            raise ValueError(f"Review TSV must have columns: {', '.join(COLUMNS)}")
        rows = list(reader)
    for number, row in enumerate(rows, 2):
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"Invalid review row {number}")
        start, end = float(row["start"]), float(row["end"])
        if not all(math.isfinite(t) for t in (start, end)) or start < 0 or end <= start:
            raise ValueError(f"Invalid timing in review row {number}")
        if row["status"] not in STATUSES or not row["sentence"].strip():
            raise ValueError(f"Invalid status or empty sentence in review row {number}")
    return rows


def write_review(path: str, rows: list[dict]) -> None:
    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    # Replace atomically so interrupted reviews retain the last saved choices.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="",
                                     dir=target.parent, delete=False) as fh:
        temporary = Path(fh.name)
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)
    try:
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def prepare_review(video: str, subs: str | None, output: str, offset: float = 0,
                   padding: float = 0.15, subtitle_stream: int | None = None) -> int:
    import pysubs2

    source = Path(video).expanduser().resolve(strict=True)
    target = Path(output).expanduser()
    if target.exists():
        raise ValueError(f"Review already exists: {target}; choose another output path")
    if not math.isfinite(offset) or not math.isfinite(padding) or padding < 0:
        raise ValueError("Offset must be finite and padding must be finite and >= 0")
    if (subs is None) == (subtitle_stream is None):
        raise ValueError("Choose either --subs or --subtitle-stream")
    if subtitle_stream is not None:
        with tempfile.TemporaryDirectory() as directory:
            extracted = str(Path(directory) / "subtitles.ass")
            extract_subtitles(str(source), subtitle_stream, extracted)
            subtitles = pysubs2.load(extracted)
    else:
        subtitles = pysubs2.load(str(Path(subs).expanduser()))
    rows = []
    for cue in subtitles:
        if cue.is_comment:
            continue
        sentence = " ".join(extract_visible_text(cue.plaintext).split())
        start = max(0, cue.start / 1000 + offset - padding)
        end = cue.end / 1000 + offset + padding
        if not sentence or end <= start:
            continue
        rows.append(dict(status="pending", video=str(source), start=f"{start:.3f}",
                         end=f"{end:.3f}", sentence=sentence))
    write_review(output, rows)
    return len(rows)


def review_cards(path: str, ask: Callable = input, audio_stream: int = 0) -> None:
    if audio_stream < 0:
        raise ValueError("Audio stream must be >= 0")
    rows = read_review(path)
    index = 0
    history: list[tuple[int, dict, dict | None]] = []
    while True:
        while index < len(rows) and rows[index]["status"] != "pending":
            index += 1
        complete = index == len(rows)
        if complete:
            print("Review complete.")
            if not any(row["status"] in {"keep", "skip"} for row in rows):
                return
        else:
            row = rows[index]
            print(f"\n[{index + 1}/{len(rows)}] {row['start']}s - {row['end']}s\n{row['sentence']}")
            if index + 1 < len(rows) and rows[index + 1]["status"] == "pending":
                following = rows[index + 1]
                print(f"Next ({following['start']}s - {following['end']}s): {following['sentence']}")
        while True:
            try:
                prompt = "[u]ndo / [q]uit (Enter to finish): " if complete else "[k]eep / [s]kip / [p]lay / [m]erge next / [u]ndo / [q]uit: "
                answer = ask(prompt).strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                return
            if answer == "q" or (complete and not answer):
                return
            if answer == "u":
                if history:
                    index, original, removed = history.pop()
                    rows[index] = original
                    if removed is not None:
                        rows.insert(index + 1, removed)
                    write_review(path, rows)
                    break
                previous = next((i for i in range(index - 1, -1, -1)
                                 if rows[i]["status"] in {"keep", "skip"}), None)
                if previous is None:
                    print("Nothing to undo.")
                    continue
                rows[previous]["status"] = "pending"
                write_review(path, rows)
                index = previous
                break
            if answer == "m" and not complete:
                if index + 1 == len(rows):
                    print("No next cue to merge.")
                    continue
                following = rows[index + 1]
                if following["status"] != "pending" or following["video"] != row["video"]:
                    print("Merge requires a pending next cue from the same video.")
                    continue
                history.append((index, row.copy(), following.copy()))
                row["start"] = f"{min(float(row['start']), float(following['start'])):.3f}"
                row["end"] = f"{max(float(row['end']), float(following['end'])):.3f}"
                row["sentence"] = f"{row['sentence']} {following['sentence']}"
                del rows[index + 1]
                write_review(path, rows)
                break
            if answer == "p" and not complete:
                require_command("ffplay")
                subprocess.run(["ffplay", "-loglevel", "error", "-autoexit", "-ss",
                                row["start"], "-t", str(float(row["end"]) - float(row["start"])),
                                "-ast", f"a:{audio_stream}",
                                "-i", row["video"]], stdin=subprocess.DEVNULL, check=True)
            elif answer in {"k", "s"} and not complete:
                history.append((index, row.copy(), None))
                row["status"] = "keep" if answer == "k" else "skip"
                write_review(path, rows)
                index += 1
                break


def extract_card(row: dict, output: Path, screenshot: bool = False,
                 audio_stream: int = 0) -> dict:
    if audio_stream < 0:
        raise ValueError("Audio stream must be >= 0")
    require_command("ffprobe")
    source = Path(row["video"]).resolve(strict=True)
    stat = source.stat()
    identity = repr((str(source), stat.st_size, stat.st_mtime_ns, row["start"],
                     row["end"], audio_stream)).encode()
    basename = "saiki_video_" + hashlib.sha256(identity).hexdigest()[:24]
    media = output / "media"
    media.mkdir(parents=True, exist_ok=True)
    audio = media / f"{basename}.mp3"
    duration = float(row["end"]) - float(row["start"])
    command = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-ss", row["start"],
               "-i", str(source), "-t", str(duration), "-map", f"0:a:{audio_stream}",
               "-vn", "-c:a", "libmp3lame", str(audio)]
    subprocess.run(command, check=True, capture_output=True)
    if not audio.is_file() or not audio.stat().st_size:
        raise RuntimeError("No audio extracted; check subtitle timings and audio stream")
    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:0", "-count_frames",
             "-show_entries", "stream=nb_read_frames", "-of", "json", str(audio)],
            check=True, capture_output=True, text=True,
        )
        streams = json.loads(probe.stdout).get("streams", [])
        if not streams or int(streams[0].get("nb_read_frames", 0)) <= 0:
            raise ValueError("No decoded audio frames")
    except (subprocess.CalledProcessError, ValueError) as exc:
        audio.unlink(missing_ok=True)
        raise RuntimeError("No playable audio extracted; check subtitle timings and audio stream") from exc
    image = None
    if screenshot:
        image = media / f"{basename}.jpg"
        midpoint = (float(row["start"]) + float(row["end"])) / 2
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-ss",
                        str(midpoint), "-i", str(source), "-frames:v", "1", str(image)],
                       check=True, capture_output=True)
        if not image.is_file() or not image.stat().st_size:
            raise RuntimeError("No screenshot extracted; check subtitle timings")
    return {"audio": audio.resolve(), "image": image.resolve() if image else None}


def export_cards(review: str, output: str, screenshot: bool = False,
                 audio_stream: int = 0) -> int:
    rows = [r for r in read_review(review) if r["status"] == "keep"]
    if not rows:
        raise ValueError("No cards selected. Review the file and keep some cards first.")
    require_command("ffmpeg")
    target = Path(output).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    cards = []
    for row in rows:
        media = extract_card(row, target, screenshot, audio_stream)
        back = html.escape(row["sentence"])
        if media["image"]:
            back += f'<br><img src="{media["image"].name}">'
        cards.append([f'[sound:{media["audio"].name}]', back])
    with (target / "cards.tsv").open("w", encoding="utf-8", newline="") as fh:
        fh.write("#separator:tab\n#html:true\n")
        csv.writer(fh, delimiter="\t").writerows(cards)
    return len(cards)


def import_cards(config: Config, lang: str, review: str, output: str,
                 screenshot: bool = False, audio_stream: int = 0,
                 dry_run: bool = False, request: Callable = anki_request,
                 tags_value: str | None = None) -> ImportResult:
    tags = list(dict.fromkeys(["video"] + [
        tag.strip() for tag in (tags_value or "").split(",") if tag.strip()
    ]))
    if any(any(char.isspace() for char in tag) for tag in tags):
        raise ValueError("Tags cannot contain whitespace; use underscores or :: for source names.")
    rows = read_review(review)
    selected = [r for r in rows if r["status"] == "keep"]
    decks = config.decks_for(lang)
    if not decks:
        raise ValueError(f"No deck configured for language: {lang}")
    if not selected:
        raise ValueError("No cards selected. Review the file and keep some cards first.")
    if dry_run:
        print(f"Tags: {', '.join(tags)}")
        for row in selected:
            print(f"{row['start']} - {row['end']}: {row['sentence']}")
        return ImportResult(len(selected), 0, 0)
    require_command("ffmpeg")
    front, back = config.fields.get("front", "Front"), config.fields.get("back", "Back")
    if front == back:
        raise ValueError("Front and back fields must be distinct")
    added, errors = 0, []
    for row in selected:
        try:
            media = extract_card(row, Path(output).expanduser().resolve(), screenshot, audio_stream)
            note = dict(deckName=decks[0], modelName=config.note_model,
                        fields={front: "", back: html.escape(row["sentence"])},
                        options={"allowDuplicate": False}, tags=tags,
                        audio=[dict(path=str(media["audio"]), filename=media["audio"].name, fields=[front])])
            if media["image"]:
                note["fields"][back] += "<br>"
                note["picture"] = [dict(path=str(media["image"]), filename=media["image"].name, fields=[back])]
            note_id = request("addNote", url=config.anki_connect_url, note=note)
            if note_id is None:
                raise RuntimeError("Anki returned no note ID")
        except Exception as exc:
            errors.append(f"{row['sentence']}: {exc}")
            continue
        row["status"] = "imported"
        # Persist each success before proceeding, so retries omit imported cards.
        write_review(review, rows)
        added += 1
    return ImportResult(len(selected), added, len(errors), errors)
