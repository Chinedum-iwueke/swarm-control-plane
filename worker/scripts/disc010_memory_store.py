"""Offline ASD-006 publication and follow-up selection, separate from live queues."""

import json
import sqlite3
from contextlib import closing, contextmanager

from pydantic import BaseModel, ConfigDict, Field, model_validator

from disc010_memory import Digest, identity, recall, reviewed_observation


class Sample(BaseModel):
    """Trusted registry entry. UTC [start, end) includes warmup and label tails."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    population: Digest
    snapshot: Digest
    start: int = Field(ge=0)
    end: int = Field(gt=0)

    @model_validator(mode="after")
    def ordered(self):
        if self.start >= self.end:
            raise ValueError("empty sample")
        return self

    @property
    def key(self):
        return identity(self.model_dump())


def family(frame, contract, sample):
    invariant = {k: v for k, v in contract.items()
                 if k not in {"target_horizon_bars", "lookback_bars"}}
    return identity([sample.population, frame, invariant])


@contextmanager
def ledger(path):
    """Use a dedicated file in a private operator directory, never the agent DB."""
    if path.is_symlink():
        raise ValueError("invalid ledger path")
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS observations (
                pin TEXT PRIMARY KEY, family TEXT NOT NULL, payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS by_family ON observations(family);
            CREATE TABLE IF NOT EXISTS looks (
                id TEXT PRIMARY KEY, family TEXT NOT NULL, parent TEXT NOT NULL,
                sample TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL,
                recorded_at INTEGER NOT NULL, contract TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS prior_windows ON looks(family,start,end);
        """)
        yield db


def publish(db, *, sample, **evidence):
    parent = reviewed_observation(**evidence)
    if parent["sample"] != sample.key:
        raise ValueError("review covers a different sample")
    pin = identity(parent)
    scope = family(parent["frame"], parent["contract"], sample)
    with db:
        db.execute("INSERT INTO observations VALUES (?,?,?) ON CONFLICT(pin) DO NOTHING",
                   (pin, scope, json.dumps(parent, allow_nan=False)))
        stored = db.execute("SELECT payload FROM observations WHERE pin=?", (pin,)).fetchone()
        if identity(json.loads(stored[0])) != pin:
            raise ValueError("altered observation")
    return pin


def institutional_packet(db, *, sample, venue, required_columns, cleared_until, **evidence):
    """Build the exact packet for the existing authenticated DISC-010 publisher."""
    pin = publish(db, sample=sample, **evidence)
    payload = db.execute("SELECT payload FROM observations WHERE pin=?", (pin,)).fetchone()[0]
    review = evidence["review"].decode("utf-8")
    return dict(memory=json.loads(payload), memory_digest=pin, sample=sample.model_dump(),
                investigator=evidence["investigator"], reviewer=json.loads(review)["reviewer"],
                review_json=review, venue=venue, required_columns=sorted(set(required_columns)),
                cleared_until=cleared_until)


def _matches(db, *, sample, registry, approved_memories, approved_reviews,
             allowed_catalogs, now, frame, available, contract):
    if registry.get(sample.key) != sample:
        raise ValueError("unregistered sample")
    scope = family(frame, contract, sample)
    # Different archive versions over the same observations are not new looks.
    look = identity([scope, sample.start, sample.end, contract])
    count, duplicate, overlap = db.execute(
        """SELECT count(*), max(id=?), max(start < ? AND end > ?)
           FROM looks WHERE family=?""",
        (look, sample.end, sample.start, scope)).fetchone()
    rows = db.execute("SELECT pin,payload FROM observations WHERE family=? ORDER BY pin", (scope,))
    matches = []
    for pin, payload in rows:
        if pin not in approved_memories:
            continue
        parent = json.loads(payload)
        if identity(parent) != pin:
            raise ValueError("altered observation")
        old = registry.get(parent["sample"])
        if (not old or old.key != parent["sample"] or old.population != sample.population
                or parent["review"] not in approved_reviews):
            continue
        child = recall(parent, approved_memories=approved_memories, now=now,
                       allowed_catalogs=allowed_catalogs, frame=frame, available=available,
                       contract=contract, sample=sample.key, prior_look_ids=())
        if child is None:
            continue
        same = (old.start, old.end) == (sample.start, sample.end)
        intersects = old.start < sample.end and old.end > sample.start
        if duplicate or (same and not child["changed_fields"]):
            child["relation"] = "duplicate"
        elif (intersects or overlap) and not child["changed_fields"]:
            child["relation"] = "overlapping_sample"
        child.update(look_id=look, prior_looks=count, sample=sample.key,
                     overlaps_parent=intersects, overlaps_prior_look=bool(overlap),
                     source_checkpoint=parent["checkpoint"], review=parent["review"],
                     prerequisites=parent["prerequisites"], expires_at=parent["expires_at"])
        matches.append(child)
    # Do not let a caller cherry-pick the disjoint parent of a used sample.
    repeated = any(m["relation"] == "duplicate" for m in matches)
    overlaps = any(m["overlaps_parent"] for m in matches)
    for child in matches:
        child["overlaps_any_parent"] = overlaps
        if repeated:
            child["relation"] = "duplicate"
        elif overlaps and child["relation"] == "replication_candidate":
            child["relation"] = "overlapping_sample"
    return matches


def discover(db, **query):
    """Read-only selection. An empty list is not evidence against a question."""
    with db:
        db.execute("BEGIN")
        return _matches(db, **query)


def record_look(db, *, parent_memory, **query):
    """Atomically recheck eligibility and count a look, not permission to run it."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        matches = _matches(db, **query)
        chosen = next((m for m in matches if m["parent_memory"] == parent_memory), None)
        if not chosen or any(m["relation"] == "duplicate" for m in matches):
            raise ValueError("ineligible or duplicate look")
        sample = query["sample"]
        scope = family(query["frame"], query["contract"], sample)
        db.execute("INSERT INTO looks VALUES (?,?,?,?,?,?,?,?)",
                   (chosen["look_id"], scope, parent_memory, sample.key, sample.start,
                    sample.end, query["now"], json.dumps(query["contract"], sort_keys=True)))
        return chosen
