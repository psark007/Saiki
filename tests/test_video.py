from copy import deepcopy
import csv
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from saiki.config import Config, DEFAULT_CONFIG
from saiki.text import extract_first_visible_line
from saiki.video import (export_cards, extract_subtitles, import_cards, list_tracks,
                         prepare_review, read_review, review_cards, write_review)


class VideoTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.video = self.root / "episode.mkv"
        self.video.touch()
        self.review = str(self.root / "review.tsv")
        self.rows = [dict(status="pending", video=str(self.video), start="0.100",
                          end="0.900", sentence="A < B & C")]
        write_review(self.review, self.rows)

    def test_prepare_subtitles_and_protect_existing_choices(self):
        subs = self.root / "test.srt"
        subs.write_text("1\n00:00:00,100 --> 00:00:00,900\n<i>Hello</i>\nWorld\n", encoding="utf-8")
        target = str(self.root / "new.tsv")
        self.assertEqual(prepare_review(str(self.video), str(subs), target, offset=0.5), 1)
        row = read_review(target)[0]
        self.assertEqual(row["sentence"], "Hello World")
        self.assertEqual((row["start"], row["end"], row["status"]), ("0.450", "1.550", "pending"))
        with self.assertRaises(ValueError):
            prepare_review(str(self.video), str(subs), target)

    def test_review_saves_and_resumes(self):
        rows = self.rows + [{**self.rows[0], "sentence": "Second"}]
        write_review(self.review, rows)
        answers = iter(["k", "q"])
        review_cards(self.review, ask=lambda _: next(answers))
        self.assertEqual([r["status"] for r in read_review(self.review)], ["keep", "pending"])
        answers = iter(["s", "q"])
        review_cards(self.review, ask=lambda _: next(answers))
        self.assertEqual([r["status"] for r in read_review(self.review)], ["keep", "skip"])

    def test_undo_skip_returns_to_previous_card(self):
        write_review(self.review, self.rows + [{**self.rows[0], "sentence": "Second"}])
        answers = iter(["s", "u", "k", "q"])
        review_cards(self.review, ask=lambda _: next(answers))
        self.assertEqual([r["status"] for r in read_review(self.review)], ["keep", "pending"])

    def test_review_playback_selects_requested_audio_track(self):
        for stream in (0, 1):
            with self.subTest(stream=stream):
                answers = iter(["p", "q"])
                with patch("saiki.video.require_command"), patch("saiki.video.subprocess.run") as run:
                    review_cards(self.review, ask=lambda _: next(answers), audio_stream=stream)
                command = run.call_args.args[0]
                self.assertEqual(command[command.index("-ast") + 1], f"a:{stream}")
                self.assertEqual(command[command.index("-ss") + 1], "0.100")
                self.assertEqual(read_review(self.review), self.rows)

    def test_review_rejects_negative_audio_track(self):
        with self.assertRaisesRegex(ValueError, ">= 0"):
            review_cards(self.review, audio_stream=-1)
        self.assertEqual(read_review(self.review), self.rows)

    def test_review_cli_forwards_audio_track(self):
        from saiki.cli import main

        with patch("saiki.cli.review_cards") as review, patch("sys.stdin.isatty", return_value=True):
            code = main(["video", "review", self.review, "--audio-stream", "1"])
        self.assertEqual(code, 0)
        review.assert_called_once_with(self.review, audio_stream=1)

    def test_repeated_undo_is_saved_before_quitting(self):
        write_review(self.review, self.rows + [{**self.rows[0], "sentence": "Second"}])
        answers = iter(["k", "s", "u", "u", "q"])
        review_cards(self.review, ask=lambda _: next(answers))
        self.assertEqual([r["status"] for r in read_review(self.review)], ["pending", "pending"])

    def test_undo_on_resumed_complete_review_preserves_imported_cards(self):
        write_review(self.review, [
            {**self.rows[0], "status": "skip"},
            {**self.rows[0], "status": "imported", "sentence": "Imported"},
        ])
        answers = iter(["u", "k", "q"])
        review_cards(self.review, ask=lambda _: next(answers))
        self.assertEqual([r["status"] for r in read_review(self.review)], ["keep", "imported"])

    def test_undo_without_previous_choice_leaves_review_unchanged(self):
        answers = iter(["u", "q"])
        review_cards(self.review, ask=lambda _: next(answers))
        self.assertEqual(read_review(self.review), self.rows)

    def test_vtt_and_ass_subtitles(self):
        import pysubs2

        subtitles = pysubs2.SSAFile()
        subtitles.events = [pysubs2.SSAEvent(start=100, end=900, text="Hello\\NWorld")]
        for extension in ("vtt", "ass"):
            with self.subTest(extension=extension):
                source = self.root / f"subtitles.{extension}"
                subtitles.save(str(source))
                output = str(self.root / f"{extension}.tsv")
                self.assertEqual(prepare_review(str(self.video), str(source), output), 1)
                self.assertEqual(read_review(output)[0]["sentence"], "Hello World")

    def test_merge_joins_text_and_timings_and_saves_for_resume(self):
        rows = [self.rows[0], {**self.rows[0], "start": "0.800", "end": "2.500", "sentence": "Second"}]
        write_review(self.review, rows)
        answers = iter(["m", "q"])
        review_cards(self.review, ask=lambda _: next(answers))
        merged = read_review(self.review)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["sentence"], "A < B & C Second")
        self.assertEqual((merged[0]["start"], merged[0]["end"]), ("0.100", "2.500"))
        answers = iter(["k", "q"])
        review_cards(self.review, ask=lambda _: next(answers))
        self.assertEqual(read_review(self.review)[0]["status"], "keep")

    def test_repeated_merges_and_keep_can_be_undone(self):
        rows = self.rows + [{**self.rows[0], "sentence": "Second"},
                            {**self.rows[0], "sentence": "Third"}]
        write_review(self.review, rows)
        answers = iter(["m", "m", "k", "u", "u", "u", "q"])
        review_cards(self.review, ask=lambda _: next(answers))
        self.assertEqual(read_review(self.review), rows)

    def test_merge_refuses_decided_cues_and_other_videos(self):
        for changes in ({"status": "keep"}, {"status": "skip"}, {"status": "imported"},
                        {"video": "/another/video.mkv"}):
            with self.subTest(changes=changes):
                rows = self.rows + [{**self.rows[0], **changes}]
                write_review(self.review, rows)
                answers = iter(["m", "q"])
                review_cards(self.review, ask=lambda _: next(answers))
                self.assertEqual(read_review(self.review), rows)

    def test_merge_at_last_cue_leaves_it_unchanged(self):
        answers = iter(["m", "q"])
        review_cards(self.review, ask=lambda _: next(answers))
        self.assertEqual(read_review(self.review), self.rows)

    def test_bad_times_rejected(self):
        for start, end in [("nan", "1"), ("0", "inf"), ("1", "0"), ("-1", "1")]:
            write_review(self.review, [{**self.rows[0], "start": start, "end": end}])
            with self.assertRaises(ValueError):
                read_review(self.review)

    def test_bitmap_and_invalid_subtitle_tracks_rejected(self):
        with patch("saiki.video.list_tracks", return_value=[
            dict(type="subtitle", codec="hdmv_pgs_subtitle")
        ]):
            with self.assertRaisesRegex(ValueError, "OCR"):
                extract_subtitles(str(self.video), 0, str(self.root / "subs.srt"))
            with self.assertRaisesRegex(ValueError, "not found"):
                extract_subtitles(str(self.video), 1, str(self.root / "subs.srt"))
            with self.assertRaisesRegex(ValueError, ">= 0"):
                extract_subtitles(str(self.video), -1, str(self.root / "subs.srt"))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg and ffprobe required")
    def test_embedded_subtitle_selection(self):
        first = self.root / "first.srt"
        second = self.root / "second.srt"
        first.write_text("1\n00:00:00,100 --> 00:00:00,900\nFirst language\n", encoding="utf-8")
        second.write_text("1\n00:00:00,100 --> 00:00:00,900\nSecond language\n", encoding="utf-8")
        subprocess.run([
            "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=2", "-i", str(first), "-i", str(second),
            "-map", "0:a", "-map", "1:s", "-map", "2:s", "-c:a", "aac", "-c:s", "srt",
            "-metadata:s:s:0", "language=eng", "-metadata:s:s:1", "language=jpn",
            "-metadata:s:s:1", "title=Full dialogue", str(self.video),
        ], check=True, capture_output=True)
        tracks = list_tracks(str(self.video))
        self.assertEqual([(t["type"], t["index"]) for t in tracks],
                         [("audio", 0), ("subtitle", 0), ("subtitle", 1)])
        self.assertEqual(tracks[2]["stream_index"], 2)
        self.assertEqual(tracks[2]["language"], "jpn")
        self.assertEqual(tracks[2]["title"], "Full dialogue")
        for index, sentence in [(0, "First language"), (1, "Second language")]:
            output = str(self.root / f"embedded-{index}.tsv")
            self.assertEqual(prepare_review(str(self.video), None, output, subtitle_stream=index), 1)
            row = read_review(output)[0]
            self.assertEqual(row["sentence"], sentence)
            self.assertEqual(row["start"], "0.000")
            self.assertAlmostEqual(float(row["end"]), 1.05, delta=0.05)
        extracted = str(self.root / "extracted.srt")
        extract_subtitles(str(self.video), 1, extracted)
        self.assertIn("Second language", Path(extracted).read_text())
        with self.assertRaisesRegex(ValueError, "already exists"):
            extract_subtitles(str(self.video), 0, extracted)

    def test_prepare_requires_one_subtitle_source(self):
        output = str(self.root / "new.tsv")
        with self.assertRaisesRegex(ValueError, "Choose either"):
            prepare_review(str(self.video), None, output)
        with self.assertRaisesRegex(ValueError, "Choose either"):
            prepare_review(str(self.video), "subs.srt", output, subtitle_stream=0)

    def test_no_selection_does_not_extract(self):
        with patch("saiki.video.extract_card") as extract:
            with self.assertRaises(ValueError):
                export_cards(self.review, str(self.root / "out"))
            extract.assert_not_called()

    def test_import_tracks_success_and_retries_failure(self):
        rows = [{**self.rows[0], "status": "keep"},
                {**self.rows[0], "status": "keep", "sentence": "Second"}]
        write_review(self.review, rows)
        request = Mock(side_effect=[123, RuntimeError("offline")])
        media = dict(audio=self.root / "clip.mp3", image=self.root / "frame.jpg")
        with patch("saiki.video.require_command"), patch("saiki.video.extract_card", return_value=media):
            result = import_cards(Config(deepcopy(DEFAULT_CONFIG)), "jp", self.review,
                                  str(self.root), request=request)
        self.assertEqual((result.added, result.failed), (1, 1))
        self.assertEqual([r["status"] for r in read_review(self.review)], ["imported", "keep"])
        note = request.call_args_list[0].kwargs["note"]
        self.assertEqual(note["fields"]["Back"], "A &lt; B &amp; C<br>")
        self.assertEqual(note["tags"], ["video"])
        self.assertIn("picture", note)

    def test_import_and_export_back_layout(self):
        config = Config({**DEFAULT_CONFIG, "fields": {"front": "Listening", "back": "Sentence"}})
        row = {**self.rows[0], "status": "keep", "sentence": "日本語の文章。 A < B & C"}
        escaped = "日本語の文章。 A &lt; B &amp; C"
        output = self.root / "export"
        for screenshot in (False, True):
            with self.subTest(screenshot=screenshot):
                write_review(self.review, [row])
                media = {"audio": self.root / "clip.mp3", "image": self.root / "frame.jpg" if screenshot else None}
                request = Mock(return_value=123)
                with patch("saiki.video.require_command"), patch("saiki.video.extract_card", return_value=media):
                    export_cards(self.review, str(output), screenshot=screenshot)
                    result = import_cards(config, "jp", self.review, str(output),
                                          screenshot=screenshot, request=request)
                self.assertEqual(result.added, 1)
                note = request.call_args.kwargs["note"]
                self.assertEqual(note["fields"], {"Listening": "", "Sentence": escaped + ("<br>" if screenshot else "")})
                self.assertEqual(note["audio"], [{"path": str(media["audio"]), "filename": "clip.mp3", "fields": ["Listening"]}])
                if screenshot:
                    self.assertEqual(note["picture"], [{"path": str(media["image"]), "filename": "frame.jpg", "fields": ["Sentence"]}])
                else:
                    self.assertNotIn("picture", note)
                with (output / "cards.tsv").open(encoding="utf-8", newline="") as fh:
                    next(fh)
                    next(fh)
                    _, back = next(csv.reader(fh, delimiter="\t"))
                self.assertEqual(back, note["fields"]["Sentence"] + ('<img src="frame.jpg">' if screenshot else ""))
                self.assertEqual(extract_first_visible_line(back), row["sentence"])

    def test_dry_run_does_not_touch_media_or_anki(self):
        write_review(self.review, [{**self.rows[0], "status": "keep"}])
        request = Mock()
        with patch("saiki.video.extract_card") as extract:
            result = import_cards(Config(deepcopy(DEFAULT_CONFIG)), "jp", self.review,
                                  str(self.root), dry_run=True, request=request)
        self.assertEqual(result.processed, 1)
        request.assert_not_called()
        extract.assert_not_called()

    def test_source_tags_reach_anki_without_duplicates(self):
        write_review(self.review, [{**self.rows[0], "status": "keep"}])
        request = Mock(return_value=123)
        media = dict(audio=self.root / "clip.mp3", image=None)
        with patch("saiki.video.require_command"), patch("saiki.video.extract_card", return_value=media):
            result = import_cards(Config(deepcopy(DEFAULT_CONFIG)), "jp", self.review,
                                  str(self.root), request=request,
                                  tags_value=" source::Example_Show::S01E02, listening, video, listening, ")
        self.assertEqual(result.added, 1)
        self.assertEqual(request.call_args.kwargs["note"]["tags"],
                         ["video", "source::Example_Show::S01E02", "listening"])

    def test_invalid_tags_fail_before_extraction(self):
        with patch("saiki.video.extract_card") as extract:
            with self.assertRaisesRegex(ValueError, "whitespace"):
                import_cards(Config(deepcopy(DEFAULT_CONFIG)), "jp", self.review,
                             str(self.root), tags_value="Example Show")
        extract.assert_not_called()

    def test_video_import_cli_forwards_tags(self):
        from saiki.cli import main
        from saiki.importer import ImportResult

        with patch("saiki.cli.import_cards", return_value=ImportResult(1, 1, 0)) as importer:
            code = main(["video", "import", "jp", self.review, "--out", str(self.root),
                         "--tags", "source::Example_Show"])
        self.assertEqual(code, 0)
        self.assertEqual(importer.call_args.kwargs["tags_value"], "source::Example_Show")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg and ffprobe required")
    def test_out_of_range_audio_is_not_imported(self):
        source = self.root / "short.wav"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi",
                        "-i", "sine=duration=1", str(source)], check=True, capture_output=True)
        write_review(self.review, [{**self.rows[0], "status": "keep", "video": str(source),
                                    "start": "10", "end": "11"}])
        request = Mock()
        result = import_cards(Config(deepcopy(DEFAULT_CONFIG)), "jp", self.review,
                              str(self.root / "output"), request=request)
        self.assertEqual((result.added, result.failed), (0, 1))
        self.assertIn("No playable audio", result.errors[0])
        self.assertEqual(read_review(self.review)[0]["status"], "keep")
        request.assert_not_called()
        self.assertEqual(list((self.root / "output" / "media").glob("*.mp3")), [])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg and ffprobe required")
    def test_real_media_export(self):
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi",
                        "-i", "color=c=green:s=160x120:d=2", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=2", "-c:v", "mpeg4", "-c:a", "aac",
                        "-shortest", str(self.video)], check=True, capture_output=True)
        write_review(self.review, [{**self.rows[0], "status": "keep"}])
        output = self.root / "export"
        self.assertEqual(export_cards(self.review, str(output), screenshot=True), 1)
        self.assertEqual(len(list((output / "media").glob("*.mp3"))), 1)
        self.assertEqual(len(list((output / "media").glob("*.jpg"))), 1)
        with (output / "cards.tsv").open(encoding="utf-8") as fh:
            lines = fh.readlines()
        card = next(csv.reader(lines[2:], delimiter="\t"))
        self.assertIn("[sound:saiki_video_", card[0])
        self.assertIn("A &lt; B &amp; C", card[1])
