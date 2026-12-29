# ASR Seams

**Join overlapping speech transcripts without pasting the same sentence twice.**
ASR Seams matches words by timing and text, keeps a record of each match
and gives you an offline review page for the words that differ. Export a
single transcript, SRT subtitles, WebVTT captions and the source of each word.

Use it when a meeting assistant, transcription worker or captioning pipeline
processes long recordings in overlapping clips. The core runs locally on
Python 3.11+ with no third-party dependencies. Bring word timestamps or
use the optional [Vosk example](examples/vosk_local.py) to generate them.

## Try a real boundary error

With Git and Python in a fresh virtual environment, run

```sh
python -m pip install git+https://github.com/tomamateimihaii/asr-seams.git
asr-seams demo draft
```

Open **draft/review.html** in a browser. One recognition window heard
“put the new **cheers**” where the next heard “put the new **chairs**.”
The software guessed the earlier reading. The speaker said “chairs.”

| Step | Result on the bundled example |
| --- | --- |
| Append four clips | 91 input words, with repeated phrases |
| Align words and times | 21 matched pairs and 3 spans to review |
| Choose the earlier, later and earlier readings, in order | All 69 words match the original script |

Choose the three readings and click **Save decisions**. Put the downloaded
`decisions.json` in the current folder and run

```sh
asr-seams join draft/sample/manifest.json final --review decisions.json --strict
```

To reproduce the checked result without a browser, use the example decisions
in a fresh output directory.

```sh
asr-seams join draft/sample/manifest.json checked --review draft/example-decisions.json --strict
```

The [sample](src/asr_seams/sample) contains saved word timings from Vosk's
small US English 0.15 model on a 26.8-second recording of original synthetic
speech. There are four clips, each up to ten seconds long with three seconds
of overlap. The demo compares the reviewed text to the lowercase, unpunctuated
[script](src/asr_seams/workflow.py). The result measures this one example
with human choices. Speech audio and model weights are excluded from the package.
Run `asr-seams demo` without a folder for a self-check that leaves no output files.

## Process your own recording

### 1. Split a WAV file or use your existing clips

```sh
asr-seams split meeting.wav clips --seconds 30 --overlap 4
```

The input must be an uncompressed PCM WAV. The splitter copies sample frames
and writes `clips/manifest.json`. Duration and overlap use whole seconds.
Overlap can range from zero to half the clip length. Each output directory
must be new and have an existing parent.

### 2. Get clip-relative word timestamps

If you already have timed results, see [Input formats](#input-formats).
For local speech recognition, use the example from a checkout. It was tested
on Python 3.12 with Vosk 0.3.45. Supply a **16 kHz, mono, 16-bit PCM** recording
to step 1 and an extracted [Vosk model](https://alphacephei.com/vosk/models)
appropriate for your language. Set the paths for your own folders.

```sh
python -m pip install vosk==0.3.45
git clone https://github.com/tomamateimihaii/asr-seams.git
python asr-seams/examples/vosk_local.py clips/manifest.json --model vosk-model-small-en-us-0.15
```

The adapter uses the named local model directory, starts a new recognizer per
clip and writes the expected JSON files. It refuses to overwrite results.

### 3. Review only the disagreements

```sh
asr-seams join clips/manifest.json draft-one
```

Open `draft-one/review.html`. The optional file picker takes the **original
full recording**. It plays a short preview around each disagreement from a
local object URL. For each span, keep the earlier reading, the later reading
or both in time order. Choosing an empty reading omits that span. A suggestion
remains unconfirmed until you select it.

Save the decisions before closing the tab. Partial reviews work too. To
resume, pass your decisions to the next join and open its new review page.

```sh
asr-seams join clips/manifest.json reviewed --review decisions.json --strict --json
```

For automated use, edit just the `choice` fields of `review.json`. Allowed
values are `"left"`, `"right"`, `"both"` and `null`. Decisions are bound to
the input words, timings, clip identifiers and matching tolerance. Changed
inputs or reordered items require a fresh review.

## Output files

| File | Contents |
| --- | --- |
| `transcript.txt` | One line of merged text |
| `transcript.srt`, `transcript.vtt` | Numbered cues on the full recording timeline |
| `transcript.json` | Timed words, zero-based source indices, both sides of each match and disagreement, retained clip IDs and counts |
| `review.html` | Standalone page with draft context, optional local audio and a decisions download |
| `review.json` | Editable choices for the same recording |

With unresolved spans, the text and captions are drafts that use the suggested
readings. **`--strict` exits 1 after writing the draft** if reviews remain.
A successful command exits 0. Invalid inputs and file errors exit 2.
`--json` prints a summary suitable for a pipeline. The reports contain
transcript excerpts. Protect them as you would the recording.

## Input formats

Each manifest lists clips in recording order. An example with a two-second
overlap follows. Audio names are optional for `join`.

```json
{
  "format": "asr-seams/v1",
  "clips": [
    {"id": "a", "offset_ms": 0, "duration_ms": 10000, "transcript": "a.json"},
    {"id": "b", "offset_ms": 8000, "duration_ms": 6000, "transcript": "b.json"}
  ]
}
```

Save each transcript next to the manifest. Use an array under `words` or
Vosk's `result`, or word arrays nested in `segments[].words`. Every word
has text and numeric start and end times in **seconds from its own clip**.

```json
{"words": [{"word": " afternoon", "start": 0.3, "end": 0.83}]}
```

For the second clip above, this word starts 8,300 ms into the recording.
Use an explicit empty array for silence. Segment-only transcripts lack the
timing required for this workflow. The reader rejects missing files, gaps,
triple overlaps, timestamps outside the clip, decreasing starts or ends
and words shorter than one millisecond after rounding. Files use UTF-8.
Each JSON filename must be a plain sibling name.

## Python API

After running the demo, inspect review metadata or retrieve source words
directly from Python.

```python
from pathlib import Path

from asr_seams import plain, prepare

job = prepare(
    Path("draft/sample/manifest.json"),
    review=Path("draft/example-decisions.json"),
)
assert job.transcript.unresolved == 0
assert "new chairs" in plain(job.transcript.words)
word = next(w for w in job.transcript.words if w.text == "chairs")
print(word.clip, word.index, word.start_ms)
```

## How matching works

- Work in absolute milliseconds. Compare only the words that touch a shared
  time window. A word crossing two overlaps is assigned to the first.
- Match only intersecting word intervals whose midpoints differ by at most
  350 ms (`--tolerance-ms`). Text comparison folds case, normalizes Unicode
  to NFC and removes common surrounding punctuation. Two adjacent “go”
  tokens with disjoint times stay separate.
- A dynamic program maximizes ordered one-to-one matches. Ties favor lower
  total timing drift. Each pair keeps an original reading and its timestamp
  from the side with more context near the clip boundary.
- Between matches, keep one-sided text by default. Keep both readings if
  their times are disjoint. Otherwise suggest one reading based on which
  side of the window contains the disagreement's midpoint. Every unmatched
  span in an overlap remains reviewable.

Matching is quadratic in the overlap size and limited to 512 words per side.
Files are loaded into memory. Caption grouping targets two 42-character
lines, six seconds per cue and breaks at pauses of 800 ms. Long indivisible
words and tied starts can exceed those targets. Punctuation and spacing are
heuristic. The tool cannot correct errors shared by both clips, recover
speech missed by both, or separate simultaneous speakers.

The workflow builds on the [overlapping chunk discussion](https://github.com/openai/openai-python/discussions/2307)
and [Pheme's account of word duplication during transcript merging](https://github.com/gegout/pheme/blob/main/WHISPER_CAPTURE_AND_CHUNKING.md).

## Run the tests

From a checkout, run

```sh
python -m pip install .
python -W error -m unittest discover -s tests -v
```

[MIT license](LICENSE)
