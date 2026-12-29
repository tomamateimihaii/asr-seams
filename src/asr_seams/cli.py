"""ASR Seams command line."""

import argparse
import json
import sys
from pathlib import Path

from .audio import split_wav
from .workflow import demo, export, prepare, summary


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="asr-seams", description="Join and review overlapping word-timed transcripts offline."
    )
    subs = parser.add_subparsers(dest="action", required=True)
    for name, description in (
        ("demo", "Verify a four-clip example with an optional review folder"),
        ("split", "Split uncompressed PCM WAV into overlapping clips and a manifest"),
        ("join", "Align local word timestamps and export text, captions and a review page"),
    ):
        cmd = subs.add_parser(name, help=description, description=description)
        cmd.add_argument("--json", action="store_true", help="Print summary as JSON")
        if name == "split":
            cmd.add_argument("wav", type=Path)
            cmd.add_argument("--seconds", type=int, default=30, help="Clip length in seconds (30)")
            cmd.add_argument("--overlap", type=int, default=4, help="Shared seconds (4)")
        if name == "join":
            cmd.add_argument("manifest", type=Path)
            cmd.add_argument("--review", type=Path, help="Apply decisions from a matching review")
            cmd.add_argument(
                "--tolerance-ms", type=int, default=350, help="Max midpoint drift (350)"
            )
            cmd.add_argument(
                "--strict", action="store_true", help="Exit 1 after export if unresolved"
            )
        if name == "demo":
            cmd.add_argument("destination", type=Path, nargs="?", help="New folder for the example")
        else:
            cmd.add_argument("destination", type=Path, help="New output directory")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.action == "split":
            path = split_wav(args.wav, args.destination, seconds=args.seconds, overlap=args.overlap)
            print(json.dumps({"manifest": str(path)}) if args.json else f"Created {path}")
            return 0
        if args.action == "demo":
            report = demo(args.destination)
            if args.json:
                print(json.dumps(report))
            else:
                print(
                    f"{report['input_words']} input words | {report['matched_pairs']} matched pairs"
                )
                print(
                    f"After {report['reviewed_spans']} example choices, all {report['output_words']} words match the script."
                )
                if args.destination is not None:
                    print(f"Review the original draft in {args.destination / 'review.html'}")
            return 0
        job = prepare(args.manifest, tolerance_ms=args.tolerance_ms, review=args.review)
        export(job, args.destination)
        counts = summary(job.transcript)
        if args.json:
            print(json.dumps(counts))
        else:
            print(
                f"{counts['input_words']} input words | {counts['matched_pairs']} matched pairs | "
                f"{counts['output_words']} output words"
            )
            print(f"{counts['unresolved']} unresolved of {counts['disagreements']} spans")
            print(args.destination / ("review.html" if counts["unresolved"] else "transcript.txt"))
        return int(args.strict and counts["unresolved"] > 0)
    except (ValueError, RuntimeError, OSError) as exc:
        print(
            json.dumps({"error": str(exc)}) if args.json else f"asr-seams: {exc}", file=sys.stderr
        )
        return 2
