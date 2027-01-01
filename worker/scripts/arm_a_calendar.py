"""Import one signed news or macro release from an approved public source."""

import argparse, os
from pathlib import Path
from bt.institutional.arm_a import millis
from bt.institutional.arm_a_events import Catalysts, import_release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("release", type=Path)
    parser.add_argument("signature")
    args = parser.parse_args()
    sources = os.environ["ARM_A_EVENT_SOURCES"].split(",")
    if (
        args.source not in sources
        or not args.source.isascii()
        or not args.source.isalnum()
        or args.source == "bybit"
    ):
        raise ValueError("Unapproved calendar source")
    db = Catalysts(
        Path(os.environ["ARM_A_SHARED_FRAME"]).with_suffix(".events.sqlite"), sources
    )
    try:
        key = (
            (Path(os.environ["ARM_A_EVENT_KEY_DIR"]) / args.source).read_bytes().strip()
        )
        import_release(
            db, args.source, args.release.read_bytes(), args.signature, key, millis
        )
    finally:
        db.db.close()


if __name__ == "__main__":
    main()
