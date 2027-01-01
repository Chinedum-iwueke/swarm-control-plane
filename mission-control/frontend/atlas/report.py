"""Validate independent case receipts and generate the target machine scorecard."""

import argparse
import json
from pathlib import Path

from run import ENGINES, SIZES


def combine(paths):
    rows = {}
    repeats = {}
    host = None
    for path in paths:
        receipt = json.loads(path.read_text())
        if receipt["schema"] != "atlas-renderer-lab-v1" or receipt["mode"] != "headed":
            raise ValueError("Expected headed target measurements")
        machine = receipt["hostModel"], receipt["os"]
        if host and machine != host:
            raise ValueError("Mixed targets")
        host = machine
        for row in receipt["reports"]:
            key = row["engine"], row["size"]
            if key in repeats or row.get("error"):
                raise ValueError(f"Duplicate or failed scenario {key}")
            if (
                row["frameMs"]["count"] != 60
                or row["keyboardChecks"] != 8
                or row["pointerToFrameMs"]["count"] != 8
                or not row["selectedLabel"]
                or not 0 < row["minLabels"] <= row["labels"]["max"] <= 32
                or row["sceneBytes"] != row["size"] * 24
                or row["browserRssKiB"] <= 0
            ):
                raise ValueError(f"Incomplete measurement {key}")
            if key in rows:
                repeats[key] = row
            else:
                rows[key] = row
    if set(rows) != {(engine, n) for engine in ENGINES for n in SIZES}:
        raise ValueError("Missing scale or engine")
    if (
        len(
            {
                (r["dpr"], r["cssWidth"], r["cssHeight"], r["browser"])
                for r in [*rows.values(), *repeats.values()]
            }
        )
        != 1
    ):
        raise ValueError("Viewport, pixel ratio or browser differs")
    return rows, repeats


def scorecard(rows, repeats):
    print("# Atlas renderer measurements\n")
    print(
        "Times are milliseconds. The frame columns show median and p95 across 60 camera frames. Slow counts intervals above 20 ms. Input columns show p95 through the second animation frame. The label column gives the minimum visible count. RSS and JS heap are end samples in MiB.\n"
    )
    print(
        "| Nodes | Renderer | First | Median | p95 | Slow | Key | Pointer | Labels | DOM | RSS | JS heap |"
    )
    print(
        "| ---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    )
    for n in SIZES:
        for engine in ENGINES:
            row = rows[engine, n]
            heap = (
                f"{row['heapEnd'] / 1048576:.1f}"
                if row["heapEnd"] is not None
                else "Unavailable"
            )
            print(
                f"| {n:,} | {engine} | {row['firstFrameMs']:.1f} | {row['frameMs']['median']:.1f} | "
                f"{row['frameMs']['p95']:.1f} | {row['framesOver20ms']} | "
                f"{row['keyToFrameMs']['p95']:.1f} | {row['pointerToFrameMs']['p95']:.1f} | "
                f"{row['minLabels']} | {row['domElements']:,} | {row['browserRssKiB'] / 1024:.0f} | {heap} |"
            )
    if repeats:
        print("\n## Repeat measurements\n")
        print("| Nodes | Renderer | Median | p95 | Slow | Key | Pointer | RSS |")
        print("| ---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
        for (engine, n), row in sorted(repeats.items()):
            print(
                f"| {n:,} | {engine} | {row['frameMs']['median']:.1f} | "
                f"{row['frameMs']['p95']:.1f} | {row['framesOver20ms']} | "
                f"{row['keyToFrameMs']['p95']:.1f} | {row['pointerToFrameMs']['p95']:.1f} | "
                f"{row['browserRssKiB'] / 1024:.0f} |"
            )
    print(
        "\nSee [method and limitations](README.md) before comparing memory or interpreting the frame budget."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("receipts", nargs="+", type=Path)
    scorecard(*combine(parser.parse_args().receipts))
