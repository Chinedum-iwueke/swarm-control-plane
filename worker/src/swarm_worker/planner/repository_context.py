"""Build an offline source index from reviewed Git trees. The planner only reads it."""

import argparse
import re
import sqlite3
import subprocess
import tarfile
import tempfile
from contextlib import closing
from pathlib import Path

SOURCE = {".py", ".js", ".ts", ".tsx", ".md", ".rs", ".sql", ".svelte", ".html", ".css"}
EXCLUDED = re.compile(
    r"secret|credential|password|private.key|token|vendor/|node_modules/|fixtures/|datasets?/|artifacts?/",
    re.IGNORECASE,
)
SENSITIVE = re.compile(
    r"password|api.key|bearer |secret|private key|access.token|://[^/ ]+@",
    re.IGNORECASE,
)


def index_tree(db: sqlite3.Connection, root: Path) -> None:
    repo = subprocess.check_output(
        ["git", "rev-parse", "--show-toplevel"], cwd=root, text=True
    ).strip()
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=root, text=True
    ).strip()
    prefix = root.relative_to(repo)
    if prefix == Path("."):
        raise ValueError("Select reviewed source or documentation subdirectories")
    name = Path(repo).name
    previous = db.execute(
        "SELECT revision FROM revisions WHERE repo=?", (name,)
    ).fetchone()
    if previous and previous[0] != commit:
        raise ValueError("Cannot mix revisions of a repository")
    db.execute("INSERT OR IGNORE INTO revisions VALUES (?, ?)", (name, commit))
    with (
        subprocess.Popen(
            ["git", "archive", commit, "--", str(prefix)],
            cwd=repo,
            stdout=subprocess.PIPE,
        ) as process,
        tarfile.open(fileobj=process.stdout, mode="r|") as archive,
    ):
        for entry in archive:
            path = Path(entry.name)
            if (
                not entry.isfile()
                or entry.size > 2_000_000
                or path.suffix not in SOURCE
                or EXCLUDED.search(entry.name)
                or any(p.startswith(".") for p in path.parts)
            ):
                continue
            lines = (
                archive.extractfile(entry).read().decode("utf8", "replace").splitlines()
            )
            for start in range(0, len(lines), 30):
                chunk = "\n".join(
                    "[omitted]" if SENSITIVE.search(line) else line[:300]
                    for line in lines[start : start + 30]
                )
                db.execute(
                    "INSERT INTO sources VALUES (?, ?, ?, ?)",
                    (name, entry.name, start + 1, chunk),
                )
    if process.returncode:
        raise RuntimeError("Git archive failed")


def build(output: Path, roots: list[Path]) -> None:
    output.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        temp = Path(scratch) / "sources.db"
        temp.touch(mode=0o600)
        with closing(sqlite3.connect(temp)) as db, db:
            db.execute("CREATE TABLE revisions(repo PRIMARY KEY, revision)")
            db.execute(
                "CREATE VIRTUAL TABLE sources USING fts5(repo, path, line UNINDEXED, body)"
            )
            for root in roots:
                index_tree(db, root.resolve())
        temp.replace(output)


def search(index: Path | None, turns: list) -> dict:
    if not index:
        return {"available": False}
    terms = {}
    focus = []
    for turn in reversed(turns[-4:]):
        content = turn.get("content") if isinstance(turn, dict) else turn
        if not isinstance(content, str):
            continue
        # Keep surrounding instructions from drowning out the actual question.
        if not focus and (not isinstance(turn, dict) or turn.get("role") == "founder"):
            questions = re.findall(r"[^.!?\n]+[?]", content.lower())
            if questions:
                focus = re.findall(r"[a-z][a-z0-9]{2,50}", questions[-1])[:16]
        for word in re.findall(r"[a-z][a-z0-9]{2,50}", content.lower()):
            if word not in {
                "the",
                "and",
                "what",
                "how",
                "where",
                "why",
                "for",
                "this",
                "can",
                "you",
                "does",
                "our",
                "with",
                "from",
                "that",
                "are",
            }:
                terms[word] = None
    keywords = list(terms)[:16]
    focused = [word for word in focus if word in terms] or keywords
    phrases = [f"{a} {b}" for a, b in zip(focused, focused[1:])]
    queries = [
        " OR ".join(f'"{word}"' for word in words)
        for words in (focused + phrases, keywords)
    ]
    try:
        with closing(
            sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            revisions = dict(db.execute("SELECT * FROM revisions"))
            hits = []
            seen = set()
            for query, limit in zip(queries, (5, 8)):
                if not query:
                    continue
                for repo, path, line, body in db.execute(
                    "SELECT * FROM sources WHERE sources MATCH ? ORDER BY rank LIMIT 8",
                    (query,),
                ):
                    key = f"{repo}/{path}:{line}@{revisions[repo][:12]}"
                    if key not in seen:
                        seen.add(key)
                        hits.append({"source": key, "excerpt": body[:2400]})
                    if len(hits) >= limit:
                        break
            return {"available": True, "revisions": revisions, "hits": hits}
    except (sqlite3.Error, OSError):
        return {"available": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("roots", nargs="+", type=Path)
    args = parser.parse_args()
    build(args.output, args.roots)
