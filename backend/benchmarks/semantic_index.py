"""Offline exact dense retrieval. Optional dependencies stay out of the API."""

import hashlib
import json
import sys
from itertools import zip_longest
from time import monotonic
from uuid import UUID

import numpy as np
from app.models.retrieval import EvidenceRetrievalProjection as Projection
from app.services.retrieval import _authorized_statement, projection_status
from safetensors.numpy import load_file
from sqlalchemy import func
from tokenizers import Tokenizer

MODEL = "sentence-transformers/static-retrieval-mrl-en-v1"
REVISION = "f60985c706f192d45d218078e49e5a8b6f15283a"
HASHES = {
    "model.safetensors": "164fc63ee9f9267be7378fcbd7df99d09788a2f45244c92aa99ae5a574925716",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
}
DIM = 1024
BATCH = 512


class Encoder:
    def __init__(self, directory):
        for name, expected in HASHES.items():
            if hashlib.sha256((directory / name).read_bytes()).hexdigest() != expected:
                raise ValueError(f"Unexpected {name} for {MODEL}@{REVISION}")
        self.tokens = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokens.no_padding()
        self.tokens.no_truncation()
        self.weights = load_file(str(directory / "model.safetensors"))[
            "embedding.weight"
        ]
        if self.weights.shape != (self.tokens.get_vocab_size(), DIM):
            raise ValueError("Incompatible tokenizer or weights")

    def encode(self, texts):
        # StaticEmbedding is mean pooling over token IDs without special tokens.
        tokens = self.tokens.encode_batch_fast(texts, add_special_tokens=False)
        vectors = np.zeros((len(tokens), DIM), dtype=np.float32)
        for i, item in enumerate(tokens):
            ids = item.ids
            if ids:
                for start in range(0, len(ids), 1024):
                    vectors[i] += self.weights[ids[start : start + 1024]].sum(axis=0)
                vectors[i] /= len(ids)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        vectors /= np.where(norms > 0, norms, 1)
        if not np.isfinite(vectors).all():
            raise ValueError("Nonfinite embeddings")
        return vectors


def scope(state, request, access):
    return (
        state.projection_version,
        state.source_epoch,
        state.corpus_digest,
        state.built_at,
        request.project,
        tuple(request.compatible_schema_versions),
        tuple(request.scientific_types),
        access.actor,
        access.projects,
        access.max_access_class,
    )


class SemanticIndex:
    @classmethod
    def contextual(cls, directory, archive, expected_digest, db, request, access):
        from benchmarks import contextual_index as context

        state, _, stale = projection_status(db)
        if stale or state.projection_version != request.projection_version:
            raise ValueError("Stale or incompatible projection")
        self = cls.__new__(cls)
        self.scope = scope(state, request, access)
        expected = {
            "model": context.MODEL,
            "revision": context.REVISION,
            "sha256": context.HASHES,
            "dimensions": context.DIM,
            "version": context.VERSION,
            "corpus": state.corpus_digest,
            "epoch": state.source_epoch,
            "projection": state.projection_version,
            "built_at": state.built_at.isoformat(),
            "project": request.project,
            "access": access.max_access_class,
            "schemas": request.compatible_schema_versions,
        }
        with archive.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected_digest:
                raise ValueError("Contextual index digest mismatch")
            f.seek(0)
            with np.load(f, allow_pickle=False) as data:
                meta = json.loads(str(data["metadata"]))
                if any(meta.get(k) != v for k, v in expected.items()):
                    raise ValueError("Mismatched contextual index binding")
                ids = data["ids"]
                if ids.dtype != np.dtype("S36") or not 0 < len(ids) <= 1_000_000:
                    raise ValueError("Invalid contextual identities")
                self.ids = [UUID(i.decode()) for i in ids]
                self.matrix = data["matrix"]
        if (
            self.matrix.dtype != np.float32
            or self.matrix.shape != (len(self.ids), context.DIM)
            or meta["count"] != len(self.ids)
            or not np.isfinite(self.matrix).all()
        ):
            raise ValueError("Invalid contextual matrix")
        query = (
            _authorized_statement(request, access)
            .with_only_columns(Projection.object_id)
            .order_by(Projection.object_id)
        )
        current = db.scalars(query.execution_options(yield_per=2048))
        if any(a != b for a, b in zip_longest(self.ids, current)):
            raise ValueError("Contextual index membership mismatch")
        self.metadata = {
            **meta,
            "index_digest": expected_digest,
            "metric": "exact cosine",
        }
        self.encoder = context.ContextEncoder(directory)
        return self

    def __init__(self, directory, db, request, access):
        start = monotonic()
        self.encoder = Encoder(directory)
        state, _, stale = projection_status(db)
        if stale or state.projection_version != request.projection_version:
            raise ValueError("Stale or incompatible projection")
        self.scope = scope(state, request, access)
        authorized = _authorized_statement(request, access)
        count = db.scalar(
            authorized.with_only_columns(func.count(Projection.object_id))
        )
        if not 0 < count <= 1_000_000:
            raise ValueError("Empty or oversized semantic snapshot")
        self.ids = []
        self.matrix = np.empty((count, DIM), dtype=np.float32)
        rows = db.execute(
            authorized.with_only_columns(
                Projection.object_id, Projection.content_text
            ).execution_options(yield_per=BATCH)
        )
        for batch in rows.partitions(BATCH):
            offset = len(self.ids)
            self.matrix[offset : offset + len(batch)] = self.encoder.encode(
                [r.content_text for r in batch]
            )
            self.ids.extend(r.object_id for r in batch)
            if offset % (BATCH * 200) == 0:
                print(f"Indexed {len(self.ids)}/{count}", file=sys.stderr)
        if len(self.ids) != count:
            raise ValueError("Incomplete semantic snapshot")
        self.metadata = {
            "build_statement_timeout_seconds": 60,
            "model": MODEL,
            "revision": REVISION,
            "sha256": HASHES,
            "dimensions": DIM,
            "count": count,
            "build_seconds": round(monotonic() - start, 3),
            "zero_vectors": int((~self.matrix.any(axis=1)).sum()),
            "metric": "exact cosine",
        }

    def search(self, state, request, access, limit):
        if self.scope != scope(state, request, access):
            raise ValueError("Semantic snapshot scope or projection changed")
        cosine = self.matrix @ self.encoder.encode([request.query])[0]
        if not cosine.any():
            return {}
        # Include all ties at the boundary before breaking them by canonical ID.
        k = min(limit, len(cosine))
        floor = np.partition(cosine, -k)[-k]
        indices = np.flatnonzero((cosine >= floor) & (cosine > 0))
        ordered = sorted(indices, key=lambda i: (-cosine[i], self.ids[i]))
        return {self.ids[i]: float(cosine[i]) for i in ordered[:k]}
