"""Run with python -m unittest benchmarks.test_semantic_index in the offline image."""

import hashlib
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

from app.schemas.retrieval import HybridRetrievalRequest
from app.services.evidence import EvidenceAccessContext


@unittest.skipUnless(
    os.environ.get("IRB_CONTEXT_DIR"), "requires offline contextual model"
)
class ContextTests(unittest.TestCase):
    def test_three_arm_run_and_shortlist_guard(self):
        from benchmarks import retrieval_baseline as irb
        from benchmarks.semantic_index import SemanticIndex

        directory = Path(os.environ["IRB_CONTEXT_DIR"])
        key = UUID(int=3)
        data = {
            "version": "IRB-R-1",
            "split": "development",
            "corpus": "pilot",
            "epoch": 7,
            "cases": [
                {
                    "id": "offline",
                    "direct": "book liquidity",
                    "paraphrase": "dealer inventory",
                    "anchors": {str(key): "test"},
                }
            ],
        }
        options = {
            "semantic_model": directory,
            "contextual_index": "test",
            "index_sha256": "digest",
            "cross_encoder": directory / "cross",
        }

        def run_trial(
            db,
            req,
            access,
            *,
            anchor_trace,
            semantic_index=None,
            reranker=None,
            **kwargs,
        ):
            self.assertIs(kwargs["paired_projections"], pools.return_value)
            if reranker is not None:
                self.assertEqual(len(reranker.score(req.query, ["quotes"])), 1)
            anchor_trace[key] = (
                "returned" if semantic_index else "outside_candidate_pool"
            )
            return {
                "hits": [{"object_id": key}] if semantic_index else [],
                "shortlist_digest": shortlist if reranker else "same",
                "candidate_counts": {},
                "semantic_trace": {key: 1},
                "timings_ms": {"total": 10},
                "projection_version": "test",
                "calibration": "test",
            }

        with (
            patch.object(irb, "SessionLocal"),
            patch.object(irb, "_authorized_projections") as pools,
            patch.object(irb, "check"),
            patch.object(
                irb,
                "get_evidence_object",
                return_value=SimpleNamespace(content_digest="test"),
            ),
            patch.object(irb, "_hybrid_search", side_effect=run_trial),
            patch.object(
                SemanticIndex, "contextual", return_value=SimpleNamespace(metadata={})
            ),
        ):
            shortlist = "same"
            result = irb.run(data, **options)
            self.assertEqual(pools.call_count, 2)
            self.assertEqual(
                result["summary"]["all"]["reranked"]["deltas"]["recall20"], 1
            )
            self.assertEqual(
                result["cases"][0]["semantic_pool"]["semantic_anchor_ranks"], [1]
            )
            self.assertNotIn(str(key), json.dumps(result))
            shortlist = "different"
            with self.assertRaisesRegex(ValueError, "different candidate"):
                irb.run(data, **options)

    def test_rerank_preserves_overflow_and_checks_weights(self):
        from benchmarks.contextual_index import CrossEncoder

        model = CrossEncoder(Path(os.environ["IRB_CONTEXT_DIR"]) / "cross")
        query = "What happens when interest rates rise?"
        relevant = "Rising interest rates reduce bond prices."
        unrelated = "oranges " * 600
        scores = model.score(query, [unrelated, relevant, unrelated + relevant])
        self.assertGreater(scores[1], scores[0])
        self.assertGreater(scores[2], scores[0])
        with self.assertRaisesRegex(ValueError, "Incorrect"):
            CrossEncoder(Path(os.environ["IRB_CONTEXT_DIR"]))

    def test_full_windows_and_masked_padding(self):
        import numpy as np
        from benchmarks.contextual_index import ContextEncoder

        encoder = ContextEncoder(Path(os.environ["IRB_CONTEXT_DIR"]))
        zero, short, a, b = encoder.encode(
            ["", "spreads", "market " * 300, "market " * 300 + "credit " * 300]
        )
        self.assertFalse(zero.any())
        np.testing.assert_allclose(np.linalg.norm([short, a, b], axis=1), 1, atol=1e-5)
        self.assertFalse(np.allclose(a, b))

    def test_restore_checks_identity_scope_and_hash(self):
        from benchmarks import contextual_index as ctx
        from benchmarks import semantic_index as sem

        directory = Path(os.environ["IRB_CONTEXT_DIR"])
        req = HybridRetrievalRequest(query="bid ask", project="systematic-research")
        access = EvidenceAccessContext(
            "irb-offline", frozenset({req.project}), "internal"
        )
        state = SimpleNamespace(
            projection_version=req.projection_version,
            source_epoch=42,
            corpus_digest="a" * 64,
            built_at=datetime.now(UTC),
        )
        header = {
            "project": req.project,
            "schemas": req.compatible_schema_versions,
            "access": access.max_access_class,
            "projection": state.projection_version,
            "epoch": 42,
            "corpus": state.corpus_digest,
            "built_at": state.built_at.isoformat(),
        }
        key = UUID(int=1)
        db = MagicMock()

        def stream():
            return iter(
                map(json.dumps, [header, [[str(key), "market liquidity"]], {"end": 1}])
            )

        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(sem, "projection_status", return_value=(state, "", False)),
        ):
            root = Path(temp)
            ctx.build(stream(), directory, root, 1)
            with patch.object(ctx, "embed", side_effect=AssertionError):
                ctx.build(stream(), directory, root, 1)
            path = root / "index.npz"
            digest = hashlib.sha256(path.read_bytes()).hexdigest()

            def restore():
                return sem.SemanticIndex.contextual(
                    directory, path, digest, db, req, access
                )

            db.scalars.return_value = [key]
            self.assertEqual(restore().ids, [key])
            db.scalars.return_value = [UUID(int=2)]
            with self.assertRaisesRegex(ValueError, "membership"):
                restore()
            state.source_epoch += 1
            with self.assertRaisesRegex(ValueError, "binding"):
                restore()
            path.write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "digest"):
                restore()


@unittest.skipUnless(os.environ.get("IRB_MODEL_DIR"), "requires offline model files")
class SemanticIndexTests(unittest.TestCase):
    def setUp(self):
        from benchmarks.semantic_index import Encoder, SemanticIndex, scope

        self.request = HybridRetrievalRequest(
            query="unrelated vocabulary", project="systematic-research"
        )
        self.access = EvidenceAccessContext(
            "irb-offline", frozenset({self.request.project}), "internal"
        )
        self.state = SimpleNamespace(
            projection_version=self.request.projection_version,
            source_epoch=1,
            corpus_digest="a" * 64,
            built_at="first",
        )
        self.index = SemanticIndex.__new__(SemanticIndex)
        self.index.scope = scope(self.state, self.request, self.access)
        self.index.encoder = Encoder(Path(os.environ["IRB_MODEL_DIR"]))
        self.index.ids = [UUID(int=3), UUID(int=2), UUID(int=1)]
        self.index.matrix = self.index.encoder.encode(
            ["", self.request.query, self.request.query]
        )

    def test_exact_cosine_ties_zero_and_no_truncation(self):
        import numpy as np

        hits = self.index.search(self.state, self.request, self.access, 1)
        self.assertEqual(list(hits), [UUID(int=1)])
        self.assertAlmostEqual(hits[UUID(int=1)], 1, places=5)
        self.assertFalse(self.index.matrix[0].any())
        first, second = self.index.encoder.encode(
            ["market " * 600, "market " * 600 + "credit " * 600]
        )
        self.assertFalse(np.allclose(first, second))

    def test_snapshot_must_match(self):
        for name, value in [("project", "other"), ("scientific_types", ["note"])]:
            req = self.request.model_copy(update={name: value})
            with self.assertRaises(ValueError):
                self.index.search(self.state, req, self.access, 1)
        public = EvidenceAccessContext("irb-offline", self.access.projects, "public")
        with self.assertRaises(ValueError):
            self.index.search(self.state, self.request, public, 1)
        self.state.source_epoch += 1
        with self.assertRaises(ValueError):
            self.index.search(self.state, self.request, self.access, 1)
