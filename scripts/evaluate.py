"""Score a caption transcript or same-clock playback measurements."""
import argparse
import csv
import json
import math
import re
import statistics
from collections import Counter
from pathlib import Path


def tokens(text):
    return re.findall(r"[^\W_]+(?:'[^\W_]+)*", text.casefold().replace("’", "'"))


def align(reference, hypothesis):
    """Return one minimum-edit alignment, favoring diagonals on cost ties."""
    width = len(hypothesis) + 1
    path = [bytearray(b"i") * width]
    previous = list(range(width))
    for index, word in enumerate(reference, 1):
        current = [index]
        trace = bytearray(b"d")
        for col, candidate in enumerate(hypothesis, 1):
            op = "=" if word == candidate else "s"
            cost, step = min(
                (previous[col - 1] + (op == "s"), ord(op)),
                (previous[col] + 1, ord("d")),
                (current[-1] + 1, ord("i")),
                key=lambda pair: pair[0],
            )
            current.append(cost)
            trace.append(step)
        path.append(trace)
        previous = current
    row, col = len(reference), len(hypothesis)
    steps = []
    while row or col:
        step = chr(path[row][col])
        steps.append((step, row - 1 if step != "i" else None, col - 1 if step != "d" else None))
        row -= step != "i"
        col -= step != "d"
    return list(reversed(steps))


def occurrences(words, term):
    return sum(words[index:index + len(term)] == term for index in range(len(words) - len(term) + 1))


def score(args):
    reference = tokens(args.reference.read_text())
    if not reference:
        raise ValueError("Provide a nonempty reference transcript.")
    hypothesis = tokens("\n".join(
        line for line in args.transcript.read_text().splitlines()
        if not re.match(r"^\[\d+:\d{2}:\d{2}\.\d{3}\]", line)
    ))
    steps = align(reference, hypothesis)
    counts = Counter(step for step, _, _ in steps)
    omitted = []
    repeat_insertions = 0
    pending = []
    for step, row, col in steps:
        if step == "d":
            pending.append(row)
        elif pending and step != "i":
            omitted.append(pending)
            pending = []
        if step == "i" and (
            (col > 0 and hypothesis[col - 1] == hypothesis[col])
            or (col + 1 < len(hypothesis) and hypothesis[col + 1] == hypothesis[col])
        ):
            repeat_insertions += 1
    if pending:
        omitted.append(pending)
    terms = {}
    for item in args.term:
        term = tokens(item)
        if term:
            expected, seen = occurrences(reference, term), occurrences(hypothesis, term)
            terms[item] = {"reference": expected, "hypothesis": seen, "matched_count": min(expected, seen)}
    total = sum(entry["reference"] for entry in terms.values())
    matched = sum(entry["matched_count"] for entry in terms.values())
    return {
        "words": len(reference),
        "wer": (counts["s"] + counts["d"] + counts["i"]) / len(reference),
        "substitutions": counts["s"], "deletions": counts["d"], "insertions": counts["i"],
        "adjacent_repeated_word_insertions": repeat_insertions,
        "omitted_reference_spans": [
            {"first_word": part[0] + 1, "last_word": part[-1] + 1,
             "text": " ".join(reference[index] for index in part)}
            for part in omitted
        ],
        "term_count_recall": matched / total if total else None, "terms": terms,
    }


def latency(args):
    metrics = {kind: [] for kind in ("provisional", "final")}
    names = set()
    with args.markers.open(newline="") as file:
        for row in csv.DictReader(file):
            marker = row["marker"].strip()
            if not marker or marker in names:
                raise ValueError("Use one unique label per marker.")
            names.add(marker)
            audio = float(row["spoken_s"])
            if not math.isfinite(audio) or audio < 0:
                raise ValueError(f"{marker}: invalid spoken timestamp.")
            for kind, values in metrics.items():
                if text := row[kind + "_s"].strip():
                    observed = float(text)
                    if not math.isfinite(observed) or observed < audio:
                        raise ValueError(f"{marker}: invalid display timestamp or clock alignment.")
                    values.append(observed - audio)
    if not names:
        raise ValueError("No marker observations were supplied.")
    result = {}
    for kind, values in metrics.items():
        ordered = sorted(values)
        result[kind] = {
            "observations": len(values), "missing": len(names) - len(values),
            "median_seconds": statistics.median(values) if values else None,
            "p95_seconds": ordered[math.ceil(len(ordered) * 0.95) - 1] if ordered else None,
        }
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="mode", required=True)
    words = sub.add_parser("score")
    words.add_argument("reference", type=Path)
    words.add_argument("transcript", type=Path)
    words.add_argument("--term", action="append", default=[])
    markers = sub.add_parser("latency")
    markers.add_argument("markers", type=Path)
    args = cli.parse_args()
    try:
        print(json.dumps(score(args) if args.mode == "score" else latency(args), indent=2))
    except (OSError, KeyError, ValueError) as exc:
        cli.exit(1, f"Evaluation failed: {exc}\n")


if __name__ == "__main__":
    main()
