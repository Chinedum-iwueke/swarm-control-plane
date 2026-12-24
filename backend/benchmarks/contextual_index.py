"""Offline transformer embeddings. Only the authorized snapshot crosses the private pipe."""

import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import ClassVar

import numpy as np
from tokenizers import Tokenizer

MODEL = "sentence-transformers/paraphrase-MiniLM-L3-v2"
REVISION = "4ca70771034acceecb2e72475f72050fcdde4ddc"
WEIGHTS = "model_quint8_avx2.onnx"
HASHES = {
    WEIGHTS: "7b411e18f5974428b388be5667cf76d57c2a52968e1d6b0153a30a8ccfb34204",
    "tokenizer.json": "a9576e4dadfe7f78f071a1c00ba6902cc83ec6ed7e9b590ee974950bd4d54393",
}
DIM = 384
WINDOW = 126
VERSION = "minilm-mean-window-v1"
BATCH = 512


class _Onnx:
    hashes = HASHES
    threads = 1

    def __init__(self, directory):
        import onnxruntime as rt

        for file, digest in self.hashes.items():
            if sha256((directory / file).read_bytes()).hexdigest() != digest:
                raise ValueError("Incorrect contextual model files")
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        options = rt.SessionOptions()
        options.intra_op_num_threads = self.threads
        options.inter_op_num_threads = 1
        self.model = rt.InferenceSession(
            str(directory / WEIGHTS), options, providers=["CPUExecutionProvider"]
        )


class ContextEncoder(_Onnx):
    def encode(self, texts):
        items = self.tokenizer.encode_batch_fast(texts, add_special_tokens=False)
        windows = []
        for row, item in enumerate(items):
            ids = item.ids
            windows.extend(
                (row, ids[i : i + WINDOW]) for i in range(0, len(ids), WINDOW)
            )
        windows.sort(key=lambda x: len(x[1]))
        result = np.zeros((len(items), DIM), dtype=np.float32)
        for start in range(0, len(windows), 32):
            batch = windows[start : start + 32]
            width = len(batch[-1][1]) + 2
            x = np.zeros((len(batch), width), dtype=np.int64)
            mask = np.zeros_like(x)
            for i, (_, piece) in enumerate(batch):
                x[i, : len(piece) + 2] = [101, *piece, 102]
                mask[i, : len(piece) + 2] = 1
            hidden = self.model.run(
                None,
                {
                    "input_ids": x,
                    "attention_mask": mask,
                    "token_type_ids": np.zeros_like(x),
                },
            )[0]
            # Mean pooling excludes padding. Weight long passage windows by content length.
            for i, (row, piece) in enumerate(batch):
                result[row] += hidden[i, : len(piece) + 2].mean(axis=0) * len(piece)
        norms = np.linalg.norm(result, axis=1, keepdims=True)
        result /= np.where(norms > 0, norms, 1)
        if not np.isfinite(result).all():
            raise ValueError("Nonfinite contextual vectors")
        return result


class CrossEncoder(_Onnx):
    hashes: ClassVar[dict] = {
        WEIGHTS: "2c7f4c682cf9320acb3748c619b2e21d24ef460e2f96b98b0ab6b190c5eb2ca9",
        "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    }
    threads = 3
    metadata: ClassVar[dict] = {
        "model": "cross-encoder/ms-marco-MiniLM-L-2-v2",
        "revision": "1b5cd67b15209f24824c50370e0397743aa9b787",
        "sha256": hashes,
        "shortlist": 50,
        "aggregation": "max window logit",
        "order": "after paired trials",
    }

    def score(self, query, texts):
        # Preserve the query and score every passage window, including overflow.
        self.tokenizer.enable_truncation(max_length=512, strategy="only_second")
        windows = []
        for i, text in enumerate(texts):
            pair = self.tokenizer.encode(query, text)
            windows.extend((i, piece) for piece in [pair, *pair.overflowing])
        windows.sort(key=lambda row: len(row[1].ids))
        scores = np.full(len(texts), -np.inf)
        for start in range(0, len(windows), 16):
            batch = windows[start : start + 16]
            width = len(batch[-1][1].ids)
            inputs = {
                key: np.zeros((len(batch), width), dtype=np.int64)
                for key in ("input_ids", "attention_mask", "token_type_ids")
            }
            for row, (_, piece) in enumerate(batch):
                length = len(piece.ids)
                inputs["input_ids"][row, :length] = piece.ids
                inputs["attention_mask"][row, :length] = 1
                inputs["token_type_ids"][row, :length] = piece.type_ids
            logits = self.model.run(None, inputs)[0].reshape(-1)
            if not np.isfinite(logits).all():
                raise ValueError("Invalid cross-encoder output")
            for (i, _), logit in zip(batch, logits, strict=True):
                scores[i] = max(scores[i], logit)
        return scores


def export(packet):
    from app.db.session import SessionLocal
    from app.models.retrieval import EvidenceRetrievalProjection as P
    from app.schemas.retrieval import HybridRetrievalRequest
    from app.services.retrieval import _authorized_statement, projection_status
    from benchmarks.retrieval_baseline import ACCESS, PROJECT, check
    from sqlalchemy import text

    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = '60s'"))
        check(db, packet)
        req = HybridRetrievalRequest(query="index scope", project=PROJECT, limit=20)
        state, _, _ = projection_status(db)
        print(
            json.dumps(
                {
                    "corpus": state.corpus_digest,
                    "epoch": state.source_epoch,
                    "projection": state.projection_version,
                    "built_at": state.built_at.isoformat(),
                    "project": PROJECT,
                    "access": ACCESS.max_access_class,
                    "schemas": req.compatible_schema_versions,
                }
            )
        )
        query = (
            _authorized_statement(req, ACCESS)
            .with_only_columns(P.object_id, P.content_text)
            .order_by(P.object_id)
        )
        count = 0
        for batch in db.execute(query.execution_options(yield_per=BATCH)).partitions(
            BATCH
        ):
            print(json.dumps([(str(r.object_id), r.content_text) for r in batch]))
            count += len(batch)
        print(json.dumps({"end": count}))


def initialize(model):
    global encoder
    encoder = ContextEncoder(model)


def embed(job):
    file, rows = job
    values = encoder.encode([row[1] for row in rows])
    temp = file.with_suffix(".part")
    with temp.open("wb") as out:
        np.save(out, values, allow_pickle=False)
    temp.replace(file)
    return len(rows)


def build(stream, model, cache, workers):
    os.umask(0o077)
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    header = json.loads(next(stream))
    if not header.get("corpus"):
        raise ValueError("Missing snapshot header")
    started = monotonic()
    ids = []
    files = []
    pending = []
    count = 0
    with ProcessPoolExecutor(
        max_workers=workers, initializer=initialize, initargs=(model,)
    ) as pool:
        for raw in stream:
            rows = json.loads(raw)
            if isinstance(rows, dict):
                if rows.get("end") != len(ids) or not ids:
                    raise ValueError("Incomplete authorized snapshot")
                break
            if not 0 < len(rows) <= BATCH or len(ids) + len(rows) > 1_000_000:
                raise ValueError("Invalid snapshot bounds")
            ids.extend(row[0] for row in rows)
            key = sha256((VERSION + REVISION + raw).encode()).hexdigest()
            file = cache / (key + ".npy")
            files.append(file)
            if not file.exists():
                pending.append(pool.submit(embed, (file, rows)))
            else:
                count += len(rows)
            if len(pending) >= workers * 3:
                count += pending.pop(0).result()
            if count and count % (BATCH * 50) == 0:
                print(
                    count,
                    "complete",
                    round(monotonic() - started, 1),
                    "seconds",
                    file=sys.stderr,
                )
        else:
            raise ValueError("No snapshot footer")
        for job in pending:
            count += job.result()
    if count != len(ids) or ids != sorted(set(ids)):
        raise ValueError("Missing or repeated IDs")
    matrix = np.concatenate([np.load(path, allow_pickle=False) for path in files])
    if matrix.shape != (count, DIM) or not np.isfinite(matrix).all():
        raise ValueError("Invalid index")
    header.update(
        model=MODEL,
        revision=REVISION,
        sha256=HASHES,
        version=VERSION,
        count=count,
        dimensions=DIM,
        zero_vectors=int((~matrix.any(axis=1)).sum()),
        build_seconds=round(monotonic() - started, 3),
    )
    temp = cache / "index.part.npz"
    np.savez(
        temp, matrix=matrix, ids=np.array(ids, dtype="S36"), metadata=json.dumps(header)
    )
    temp.replace(cache / "index.npz")
    print(json.dumps(header), file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 25), default=12)
    args = parser.parse_args()
    build(sys.stdin, args.model, args.cache, args.workers)
