# Saiki

**Saiki** (`採記`) is a small toolkit for Anki-based language learning workflows:
listening playlists, word mining, YouTube transcript mining, local video
flashcards, TTS sentence imports, and known/new word comparison.

The name is a coined Japanese compound from `採` as in gathering/collecting and
`記` as in remembering or recording. Pronunciation: `saiki`, roughly
"sigh-key".

```shell
saiki --help
```

## Requirements

- Python 3.12+
- [Anki](https://apps.ankiweb.net/) with [AnkiConnect](https://github.com/amikey/anki-connect)
  for reading decks and importing cards directly. Local video preparation,
  review, and TSV export do not need Anki running.
- `ffmpeg` for audio extraction and TTS conversion; `ffprobe` for video track
  inspection and extracted audio validation. Optional `ffplay` for clip playback.
- spaCy models for word mining (install after Saiki, as shown below).
  Local video cards do not require these models or a TTS backend.

## Installation

Choose either a virtual environment or a local command-line installation with
pipx. Run the installation commands from the root of this checkout (the directory
containing `pyproject.toml`).

### Virtual environment

```shell
python3.12 -m venv ~/.venv/saiki
source ~/.venv/saiki/bin/activate
pip install -U pip
pip install -e .
saiki --help
```

Activate it with `source ~/.venv/saiki/bin/activate` in each new terminal before
running Saiki. Install `ffmpeg` with your OS package manager (examples below).

For word mining, install the models for the languages you need inside the
activated environment:

```shell
python -m spacy download es_core_news_sm
python -m spacy download ja_core_news_lg
```

### Install locally (no virtual environment activation)

Use [pipx](https://github.com/pypa/pipx) to install Saiki as a command-line app.
It manages an isolated Python environment and puts the commands on your `PATH`,
so you can run `saiki` from any directory without sourcing a `.venv`.

Install pipx and ffmpeg with your OS package manager, for example:

```shell
# Fedora
sudo dnf install pipx ffmpeg

# Ubuntu / Debian
sudo apt install pipx ffmpeg

# macOS (Homebrew)
brew install pipx ffmpeg
```

Run the block for your OS, then:

```shell
pipx ensurepath
```

Open a new terminal so the `PATH` change takes effect. From the root of this
checkout (the directory containing `pyproject.toml`), install Saiki:

```shell
pipx install --python python3.12 --include-deps --editable .
saiki --help
```

Python 3.12 must be installed; you can replace `python3.12` with another installed
Python 3.12+ interpreter. Keep this checkout in place: `--editable` makes the
installed command use its source files directly. Omit `--editable` if you prefer
an independent installation that does not depend on keeping the checkout.

`--include-deps` also exposes dependency commands such as `edge-tts`, `gtts-cli`,
and `spacy`. Saiki invokes the TTS commands as subprocesses, so they must be on
`PATH` too.

For word mining, install the models using the `spacy` command supplied by this
installation (choose the languages you need):

```shell
spacy download es_core_news_sm
spacy download ja_core_news_lg
```

These install into Saiki's pipx environment. Model downloads are not required for
`saiki import` or `saiki video`. If you previously activated a virtual
environment, deactivate it or open a fresh terminal before using this installation.

### Updating

For the editable pipx installation, source changes take effect immediately.
Pull updates from the checkout root; if dependencies or entry points in
`pyproject.toml` changed, refresh the installation:

```shell
git pull
pipx install --force --include-deps --editable .
```

For a non-editable pipx installation, reinstall after every update, omitting
`--editable`. To remove either installation, run `pipx uninstall saiki`.

For a development environment installed with `pip install -e .`, source changes
are also live immediately. Activate that environment before running the update
commands; only reinstall if dependencies or scripts changed.

```shell
git pull
pip install -e .   # only needed if pyproject.toml changed
```

### Optional TTS Backends

The default `edge-tts` backend is included. To install the optional Python-backed
engines (piper, kokoro), run this from the checkout root:

```shell
pipx install --force --include-deps --editable ".[tts]"
```

Keep `".[tts]"` in subsequent reinstall commands to retain these extras. Omit
`--editable` for an independent installation. If using a manually activated
virtual environment instead, run `pip install -e ".[tts]"` inside it.

For espeak-ng, install the system package:

```shell
sudo dnf install espeak-ng
```

Other package-manager names:

```shell
sudo apt-get install espeak-ng
sudo pacman -S espeak-ng
```

Backend notes:

- `edge-tts`: included in the base installation; no API key, but it uses
  Microsoft Edge's online TTS service.
- `gtts`: included in the base installation; no API key, but it uses Google's
  online TTS service through `gtts-cli`.
- `piper`: included in the `tts` extra; you still need a compatible
  `.onnx` voice model, usually with its matching `.onnx.json` config file.
- `espeak-ng`: installed through your OS package manager, not pip.
- `kokoro`: included in the `tts` extra; you still need
  `kokoro-v1.0.onnx` and `voices-v1.0.bin`, plus any language-specific G2P
  setup required by your Kokoro release.

Example model downloads for the TTS commands below:

```shell
mkdir -p ~/.local/share/saiki/models

# Piper Spanish voice model plus matching config.
wget -O ~/.local/share/saiki/models/es_ES-davefx-medium.onnx \
  https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx
wget -O ~/.local/share/saiki/models/es_ES-davefx-medium.onnx.json \
  https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx.json

# Kokoro ONNX model plus voices bundle.
wget -O ~/.local/share/saiki/models/kokoro-v1.0.onnx \
  https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
wget -O ~/.local/share/saiki/models/voices-v1.0.bin \
  https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
```

Saiki's default `tts_model_dir` is `~/.local/share/saiki/models`. Relative
model paths such as `es_ES-davefx-medium.onnx` are resolved under that
directory. You can override it in YAML with `tts_model_dir` or for one command
with `--tts-model-dir`.

## Configuration

Defaults are built in, but you can override them with YAML:

```shell
~/.config/saiki/config.yaml
```

Or pass a config explicitly:

```shell
saiki --config ./config.yaml words jp
```

Example:

```yaml
anki_connect_url: http://localhost:8765
media_dir: ~/.var/app/net.ankiweb.Anki/data/Anki2/User 1/collection.media
audio_output_root: ~/Languages/Anki/anki-audio
word_output_root: ~/Languages/Anki/anki-words
sentence_dir: ~/Languages/Anki
tts_model_dir: ~/.local/share/saiki/models
note_model: Basic
fields:
  front: Front
  back: Back
languages:
  jp:
    name: japanese
    transcript_code: ja
    tts_backend: edge-tts
    tts_voice: ja-JP-NanamiNeural
    tts_tempo: 1
    decks: ["日本語"]
    field: Back
    word_model: ja_core_news_lg
    sentence_file: sentences_jp.txt
  es:
    name: spanish
    transcript_code: es
    tts_backend: edge-tts
    tts_voice: es-ES-ElviraNeural
    tts_tempo: 1
    decks: ["Español"]
    field: Back
    word_model: es_core_news_sm
    sentence_file: sentences_es.txt
```

A copyable template is also available at `examples/config.yaml`.

Supported language codes by default:

- `jp`
- `es`

## CLI

### Audio

Extract audio referenced by `[sound:...]` tags from configured decks and create
an `.m3u` playlist.

```shell
saiki audio jp
saiki audio es --concat
saiki audio jp --media-dir ~/.local/share/Anki2/User\ 1/collection.media --copy-only-new
```

Outputs go to `~/Languages/Anki/anki-audio/<language>/` by default.

### Words

Extract frequent words from Anki notes using AnkiConnect and spaCy.

```shell
saiki words jp
saiki words es --deck "Español"
saiki words es --query 'deck:"Español" tag:youtube'
saiki words jp --min-freq 3 --out words_jp.txt
saiki words jp --full-field
```

Output format:

```text
word frequency
```

Examples:

```text
comer 12
hablar 9
行く (行き) 8
見る (見た) 6
```

### Words from TSV Export

Extract vocabulary from an Anki TSV export file instead of using AnkiConnect:

```shell
saiki words --lang es --input Español.txt --field 2 --field-section first --output words_es_content.txt --debug words_es_debug.tsv
saiki words --lang jp --input Japanese.txt --field 2 --output words_jp_content.txt
```

When `--input` is provided, `--field` specifies the 1-based column index of the
text field (default 2). Only that column is mined; other columns such as audio
or Anki tags are ignored. By default, all blank-line-separated sections inside
the selected field are kept. Use `--field-section first` when your card format
stores target-language text before a translation or note in the same field.

The file-based pipeline:

- Parses Anki `#` header lines (`#separator:tab`, `#html:true`, `#tags column:N`)
- Uses Python's `csv` module for robust TSV parsing
- Removes `[sound:...mp3]` markers, HTML tags, URLs, and email addresses from
  the field text
- Uses the configured language's spaCy model, token filter, and output format
- Tracks POS counts, surface forms, example sentences, and source line numbers
- Tracks original spaCy lemmas for debugging

Output files produced:

- `words_<lang>_content.txt` — cleaned vocabulary
- `words_<lang>_debug.tsv` — per-entry debug info (only with `--debug`)

Debug TSV example:

```text
entry	count	pos_counts	top_surface_forms	example_sentences	source_lines	original_lemmas
comer	8	VERB:8	como, come, comen	Yo como manzanas.; Ustedes los comen con arroz.	70,979	comer
```

### Compare

Compare deck vocabulary against a target list:

```shell
saiki compare --deck-words words_es_content.txt --target-words target_es_top_1000.txt --output missing_from_deck.txt
saiki compare --deck-words words_es_content.txt --target-words target_es_top_1000.txt --min-frequency 3
```

Normalises case and strips Spanish accents for matching, so `cómo` and
`como` are treated as the same word. Use `--min-frequency` to ignore accidental
low-frequency words in the deck.

### YouTube

Mine vocabulary or sentence rows from YouTube subtitles.

```shell
saiki youtube es VIDEO_ID
saiki youtube es VIDEO_ID --top 50
saiki youtube jp VIDEO_ID --mode sentences
saiki youtube es VIDEO_ID --raw --no-stopwords
```

Export Anki-ready sentence rows:

```shell
saiki youtube es VIDEO_ID --mode sentences --out youtube.tsv
```

Export only rows that appear to contain unknown vocabulary:

```shell
saiki youtube es VIDEO_ID \
  --mode sentences \
  --out youtube_new.tsv \
  --known-words ~/Languages/Anki/anki-words/spanish/words_es.txt \
  --only-new
```

Sentence exports contain:

```text
sentence    timestamp    video_url    vocab_guess
```

### Local Video Cards

Make sentence cards with original audio from a local video and embedded text
subtitles or a sidecar SRT, ASS, or VTT file. Refresh your installation using the
[updating instructions](#updating) to install the `pysubs2` dependency into the
same environment as your `saiki` command. `ffmpeg` and `ffprobe` are required
for extraction and audio validation; `ffplay` is optional for review playback.

#### Prepare and Select Tracks

```shell
saiki video prepare episode.mkv --subs episode.srt --out episode-review.tsv
saiki video review episode-review.tsv
saiki video import jp episode-review.tsv --out episode-cards --dry-run
saiki video import jp episode-review.tsv --out episode-cards
```

For a video containing multiple subtitle or audio tracks, list them first:

```shell
saiki video tracks episode.mkv
saiki video prepare episode.mkv --subtitle-stream 1 --out episode-review.tsv
```

The listing shows codec, language, title, default/forced flags, and indexes.
`--subtitle-stream 1` selects the second subtitle track, while `--audio-stream 1`
on review/export/import selects the second audio track. Use the index next to
the track type, not the parenthesized file stream index. Choose a full dialogue
track rather than one containing only signs or forced subtitles. You must
choose either `--subs` or `--subtitle-stream` when preparing a review.

Use the same audio track for review and import, for example:

```shell
saiki video review episode-review.tsv --audio-stream 1
saiki video import jp episode-review.tsv --out episode-cards --audio-stream 1
```

Track selection is passed per command; omitting it selects the first audio
track. Extracted clips are checked for decoded audio frames before export or
import. Empty or unplayable clips fail and remain eligible for an import retry.

To save subtitles separately instead, without making any cards:

```shell
saiki video subtitles episode.mkv --subtitle-stream 1 --out episode.ass
```

Subtitle extraction supports `.srt`, `.ass`, and `.vtt` output and refuses to
overwrite existing files. Choose `.ass` to retain ASS styling and positioning;
conversion to SRT simplifies formatting. Preparation extracts internally to a
temporary file, so you do not need to save the subtitles yourself.

#### Review and Merge

Review runs in a terminal and shows each subtitle cue with its times, plus the
next pending cue for context. Nothing is selected initially.

| Key | Action |
| --- | --- |
| `k` | Keep this card. |
| `s` | Skip this card. |
| `p` | Play this segment with the selected audio track; requires `ffplay`. |
| `m` | Merge this cue with the next one. |
| `u` | Undo the last keep, skip, or merge in this session. |
| `q` | Quit and retain saved progress. |

Merge joins the text and spans both time ranges, including any gap between
them. Repeat `m` to combine more cues, then play or keep the combined card.
Only adjacent pending cues from the same video can be merged. Merges save
immediately and remain combined when you resume.

Undo reverses the last keep/skip or merge in the current session; repeat it
to go further back. Undoing a merge restores both original cues. Merge undo
history lasts only for the current review session. After resuming, undo can
still reopen previous keep/skip choices. It also works at review completion and
never changes imported cards. At the completion prompt, press Enter to finish.
Choices are saved after each card. Running review again resumes at pending cards.
You can also edit the TSV's `status` (`pending`, `keep`, `skip`), `sentence`,
`start`, and `end` columns in a spreadsheet. Times are seconds. Preserve the
column headers and save as UTF-8 TSV.

Preparation accepts `--offset 0.5` to shift cues later by half a second and
`--padding 0.15` for extra audio on each side (the default). Review files are
never overwritten by prepare. Each subtitle cue is one candidate; multiline
cues are combined, but consecutive cues are not automatically merged.

#### Import Selected Cards

Only `keep` cards are extracted or imported. Add `--screenshots` to attach a
frame from the clip midpoint, or `--audio-stream 1` to choose the second audio
track. Import uses the language's first configured deck, the configured note
model, and front/back field mappings. It attaches original audio to the front,
escaped subtitle text and optional image to the back, and the `video` tag.
The destination deck and note type must already exist in Anki. Keep Anki open
with AnkiConnect enabled for direct import. A video `--dry-run` lists the
selected text, timings, and tags without extracting media or contacting Anki;
it does not verify the media, destination deck, or note type.

Add comma-separated source tags with `--tags`, for example:

```shell
saiki video import jp episode-review.tsv --out episode-cards \
  --tags "source::Example_Show::S01E02,listening"
```

The `video` tag is always included. Use underscores rather than spaces in tags;
`::` can organize sources into Anki tag hierarchies. `--dry-run` also shows the
tags that will be applied. These tags apply to newly imported cards; cards
already marked `imported` are skipped.

Successful cards become `imported` in the review file; failures remain `keep`
for retry. A crash between Anki accepting a card and saving its status may still
require checking for a duplicate before retrying.

#### Export for Manual Import

To create files for manual Anki import instead:

```shell
saiki video export episode-review.tsv --out episode-cards --screenshots
```

Copy the files from `episode-cards/media/` into Anki's `collection.media`, then
import `episode-cards/cards.tsv` with its two columns mapped to front and back.
HTML is enabled by the export header. Export does not mark cards as `imported`
or include source tags; set tags in Anki's import dialog. Repeating export
replaces `cards.tsv` and re-extracts media for cards currently marked `keep`.

The review TSV retains the source video path and cue times. Keep the video at
that path until extraction is finished. Image-based subtitles such as PGS and
VobSub need OCR to produce a text subtitle file before use with `--subs`.

### Import

Generate TTS audio and add sentence cards to Anki.

```shell
saiki import es
saiki import jp ~/Languages/Anki/sentences_jp.txt
saiki import es youtube.tsv --tags youtube,manual
saiki import es --tts-voice es-MX-DaliaNeural
saiki import es --dry-run   # preview sentences without touching Anki or TTS
```

The importer accepts plain text sentence files and TSV/CSV files with a
`sentence` column. `text-to-speech` is always added as a tag. If `--tags` is not
provided, `AI-generated` is added.

TTS is configured per language with `tts_backend`. Supported backends are:

- `edge-tts`: default backend using Microsoft Edge neural voices; configure
  `tts_voice`.
- `gtts`: free backend using `gtts-cli`; configure `tts_code` and
  `tts_tld`.
- `piper`: local/offline neural TTS; configure `tts_model` with a model path.
  The stock Piper catalog includes Spanish voices, but not Japanese.
- `espeak-ng`: local/offline lightweight TTS; configure `tts_voice`. Spanish is
  supported; Japanese is documented as kana-only and is not recommended for
  normal Japanese sentence cards.
- `kokoro`: local/offline neural TTS; configure `tts_model`, `tts_voices`,
  `tts_voice`, and `tts_code`; some Japanese setups also need
  `tts_vocab_config`. Kokoro lists Japanese and Spanish voices, but upstream
  notes that non-English quality can be thin.

You can override backend settings for one import:

```shell
saiki import jp sentences_jp.txt \
  --tts-backend edge-tts \
  --tts-voice ja-JP-KeitaNeural
```

Voice-listing helpers:

```shell
saiki tts-voices jp
saiki tts-voices es --backend edge-tts
```

Test a TTS backend without creating Anki cards:

```shell
saiki tts-test es --out /tmp/saiki_edge_default_es.mp3
saiki tts-test jp --tts-backend edge-tts --tts-voice ja-JP-NanamiNeural --out /tmp/saiki_edge_jp.mp3
saiki tts-test es --tts-backend edge-tts --tts-voice es-ES-ElviraNeural --out /tmp/saiki_edge_es.mp3
saiki tts-test es --tts-backend gtts --tts-code es --tts-tld es --out /tmp/saiki_gtts_es.mp3
saiki tts-test es --tts-backend piper --tts-model es_ES-davefx-medium.onnx --tts-config es_ES-davefx-medium.onnx.json --out /tmp/saiki_piper_es.mp3
saiki tts-test es --tts-backend espeak-ng --tts-voice es --out /tmp/saiki_espeak_es.mp3
saiki tts-test es --tts-backend kokoro --tts-model kokoro-v1.0.onnx --tts-voices voices-v1.0.bin --tts-voice ef_dora --out /tmp/saiki_kokoro_es.mp3
```

For `kokoro`, put `tts_model`, `tts_voices`, and any needed `tts_vocab_config`
in your config file rather than typing every path each time.

### Known/New Words

Compare any generated word list against an existing known list:

```shell
saiki compare-words transcript_words.txt ~/Languages/Anki/anki-words/spanish/words_es.txt
```

This prints entries from the first file whose word key does not appear in the
second file.

## Card Assumptions

The default configuration assumes Basic notes with audio on `Front` and the
target-language sentence on `Back`. AnkiConnect word mining reads only the
first visible line by default; use `--full-field` to process the whole field.
TSV word mining processes the selected column with `--field-section all` by
default; use `--field-section first` to keep just its first section.

![anki_basic_card_jp](./figures/anki_basic_card_jp.png)

## To Do

- Add support for different Anki note/card types, including configurable field
  mappings per language and per import workflow.
- Support multiple import profiles, such as sentence cards, vocab cards, audio
  cards, and cloze cards.
- Let YouTube exports map directly into configurable note fields, not just a
  fixed `sentence` column.
- Add richer transcript filtering, such as minimum/maximum sentence length,
  duplicate removal, and punctuation cleanup.
- Add OCR support for image-based video subtitles such as PGS and VobSub.
- Improve known/new word matching with better lemmatization for transcript
  vocabulary.
- Add more language profiles beyond Japanese and Spanish.
- Build a GUI for common workflows like transcript review, sentence selection,
  import previews, and configuration editing.
- Broaden integration coverage for Anki note types and media imports.
- Add shell completion.

## Tests

```shell
pip install -e ".[dev]"
pytest
```

## License

This project is licensed under the MIT License. See [`LICENSE`](./LICENSE).
