"""Durable, budgeted orchestration; model output never grants acceptance authority."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import tempfile
import time
from copy import deepcopy
from contextlib import contextmanager
from pathlib import Path
from typing import Awaitable, Callable

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EngineeringEpisodePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(default=1, ge=1, le=1)
    max_repairs: int = Field(default=2, ge=0, le=3)
    max_model_calls: int = Field(default=8, ge=2, le=12)
    max_adjudications: int = Field(default=1, ge=0, le=2)
    focused_tests: list[str] = Field(min_length=1, max_length=20)
    review_tests: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("focused_tests", "review_tests")
    @classmethod
    def safe_selectors(cls, values):
        for value in values:
            path = value.split("::", 1)[0]
            if (not re.fullmatch(r"tests/[A-Za-z0-9_/.-]+\.py(?:::[A-Za-z0-9_]+)*", value)
                    or ".." in Path(path).parts):
                raise ValueError("episode tests must be explicit repository test selectors")
        return values


def canonical_digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class EpisodeIntegrityError(RuntimeError):
    pass


class EpisodeStore:
    def __init__(self, root: Path, binding: dict, duration: float, workspace: str):
        self.root, self.binding = root, binding
        self.duration, self.workspace = duration, workspace

    @contextmanager
    def locked(self):
        if self.root.is_symlink():
            raise EpisodeIntegrityError("episode root must not be a symlink")
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock = self.root / "lock"
        if lock.is_symlink():
            raise EpisodeIntegrityError("episode lock must not be a symlink")
        with lock.open("a+") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise EpisodeIntegrityError("episode already executing") from error
            yield

    def load(self):
        path = self.root / "state.json"
        if not path.exists():
            now = time.time()
            return dict(version=1, binding=self.binding, workspace=self.workspace,
                started_at=now, deadline=now + self.duration, stage="prepare", status="running",
                repairs=0, model_calls=0, adjudications=0, pending=None, code_digest=None,
                events=[], metrics={"model_seconds": 0.0, "deterministic_seconds": 0.0,
                    "reported_tokens": 0, "model_calls_without_usage": 0, "review_rejections": 0,
                    "review_recheck_acceptances": 0})
        if path.is_symlink() or path.stat().st_size > 4_000_000:
            raise EpisodeIntegrityError("invalid episode state file")
        envelope = json.loads(path.read_text())
        state = envelope["state"]
        if envelope["digest"] != canonical_digest(state) or state["binding"] != self.binding:
            raise EpisodeIntegrityError("episode binding or state digest mismatch")
        return state

    def save(self, state):
        fd, name = tempfile.mkstemp(dir=self.root, prefix="state-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump({"state": state, "digest": canonical_digest(state)}, stream, sort_keys=True, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.root / "state.json")
            directory = os.open(self.root, os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(name):
                os.unlink(name)


class EngineeringEpisode:
    """Callbacks execute approved tools; this controller owns transitions and budgets."""
    MODEL_STAGES = {"author", "review", "adjudicate"}
    READ_ONLY_STAGES = {"focused", "review_checks", "review", "adjudicate", "validation", "bundle"}

    def __init__(self, store: EpisodeStore, policy: EngineeringEpisodePolicy,
                 fingerprint: Callable[[], str], perform: Callable[..., Awaitable[dict]],
                 restore: Callable[[dict], None] | None = None,
                 before_stage: Callable[..., Awaitable[dict]] | None = None):
        self.store, self.policy = store, policy
        self.fingerprint, self.perform = fingerprint, perform
        self.restore = restore
        self.before_stage = before_stage

    async def run(self, *, recovery_token=None, review_recovery=None, session_recovery=None):
        with self.store.locked():
            state = self.store.load()
            # Retry restoration may relocate the workspace, not the approved checkpoint.
            retained_checkpoint = deepcopy(state)
            if self.restore:
                self.restore(state)
            if session_recovery is not None:
                request_digest = canonical_digest(session_recovery)
                consumed = any(e.get('session_recovery_digest') == request_digest for e in state['events'])
                if not consumed:
                    last = state['events'][-1] if state['events'] else {}
                    if (not isinstance(session_recovery, dict)
                            or set(session_recovery) != {'schema_version', 'checkpoint_digest'}
                            or session_recovery['schema_version'] != 'engineering-session-binding-recovery-v1'
                            or session_recovery['checkpoint_digest'] != canonical_digest(retained_checkpoint)
                            or state['status'] != 'blocked' or state.get('reason') != 'policy_violation'
                            or state['stage'] != 'author' or state.get('pending') is not None
                            or not state.get('author_session')
                            or last.get('stage') != 'author'
                            or last.get('result') != {'status': 'policy_violation',
                                'reason': 'session source/model/workspace/billing binding changed'}
                            or self.fingerprint() != state['code_digest']
                            or state['model_calls'] + 2 > self.policy.max_model_calls
                            or time.time() >= state['deadline']):
                        raise EpisodeIntegrityError('Session recovery does not match eligible retained checkpoint')
                    if self.before_stage:
                        permit = await self.before_stage('session_recovery', state)
                        if permit.get('allowed') is not True:
                            return state
                    state['events'].append({'stage': 'session_recovery',
                        'session_recovery_digest': request_digest,
                        'checkpoint_digest': canonical_digest(retained_checkpoint),
                        'prior_state': retained_checkpoint, 'code_digest': state['code_digest'],
                        'result': {'status': 'continue_reserved_repair',
                                   'evidence': 'Reapproved pre-launch binding recovery; all charges and deadline retained'}})
                    state.update(status='running', stage='author')
                    state.pop('reason', None)
                    self.store.save(state)
            if review_recovery is not None:
                request_digest = canonical_digest(review_recovery)
                consumed = any(e.get('review_recovery_digest') == request_digest for e in state['events'])
                if not consumed:
                    if (not isinstance(review_recovery, dict)
                            or set(review_recovery) != {'schema_version', 'checkpoint_digest'}
                            or review_recovery['schema_version'] != 'engineering-unrefuted-review-recovery-v1'
                            or review_recovery['checkpoint_digest'] != canonical_digest(retained_checkpoint)
                            or state['status'] != 'blocked' or state.get('reason') != 'review_disputed'
                            or state['stage'] != 'adjudicate' or self.policy.review_tests
                            or state.get('pending') is not None
                            or self.fingerprint() != state['code_digest']
                            or not state['events'] or state['events'][-1].get('result', {}).get('status') != 'disputed'
                            or state['repairs'] >= self.policy.max_repairs
                            or state['model_calls'] + 2 > self.policy.max_model_calls
                            or time.time() >= state['deadline']):
                        raise EpisodeIntegrityError('Unrefuted review recovery does not match eligible retained checkpoint')
                    if self.before_stage:
                        permit = await self.before_stage('review_recovery', state)
                        if permit.get('allowed') is not True:
                            return state
                    prior = retained_checkpoint
                    state['events'].append({'stage': 'review_recovery',
                        'review_recovery_digest': request_digest,
                        'checkpoint_digest': canonical_digest(prior), 'prior_state': prior,
                        'code_digest': state['code_digest'],
                        'result': {'status': 'repair_required', 'evidence': 'Explicit reapproved continuation; prior charges and deadline preserved'}})
                    state.update(status='running', stage='author', repairs=state['repairs'] + 1)
                    state.pop('reason', None)
                    self.store.save(state)
            if state["status"] not in {"running", "deferred"}:
                if state["status"] == "completed" and self.fingerprint() != state["code_digest"]:
                    self._finish(state, "completed_workspace_changed")
                    self.store.save(state)
                return state
            if state['status'] == 'deferred':
                if not recovery_token or recovery_token == state.get('recovery_token'):
                    return state
            state['recovery_token'] = recovery_token
            state["status"] = "running"
            state.pop('reason', None)
            if state["pending"] is not None:
                state["events"].append({"stage": state["stage"], "status": "interrupted",
                                        "reservation": state["pending"]})
                state["pending"] = None
            while state["status"] == "running":
                stage = state["stage"]
                if stage == "adjudicate" and state["adjudications"] >= self.policy.max_adjudications:
                    self._finish(state, "review_disputed")
                    break
                remaining = state["deadline"] - time.time()
                if remaining <= 0:
                    self._finish(state, "deadline_exhausted")
                    break
                if self.before_stage:
                    permit = await self.before_stage(stage, state)
                    if permit.get('allowed') is not True:
                        state.update(status='deferred', reason=permit.get('reason', 'authority'))
                        break
                    remaining = state['deadline'] - time.time()
                    if remaining <= 0:
                        self._finish(state, 'deadline_exhausted')
                        break
                before = self.fingerprint()
                if state["code_digest"] and before != state["code_digest"] and stage not in {"prepare", "author"}:
                    state["stage"] = stage = "focused"
                    state["events"].append({"status": "acceptance_invalidated", "code_digest": before})
                if stage in self.MODEL_STAGES:
                    if state["model_calls"] >= self.policy.max_model_calls:
                        self._finish(state, "model_budget_exhausted")
                        break
                    state["model_calls"] += 1
                # Reserve before the external side effect, including calls interrupted by a crash.
                reservation = len(state["events"])
                state["pending"] = reservation
                self.store.save(state)
                started = time.monotonic()
                result = await self.perform(stage, state, remaining, reservation)
                elapsed = time.monotonic() - started
                after = self.fingerprint()
                if stage in self.READ_ONLY_STAGES and after != before:
                    result = {"status": "policy_violation", "reason": "read_only_stage_changed_code"}
                event = {"stage": stage, "code_digest": after, "duration_seconds": elapsed,
                         "result": result, "receipt_id": canonical_digest([self.store.binding, reservation, stage, after, result])}
                state["events"].append(event)
                state["pending"] = None
                state["code_digest"] = after
                state["metrics"]["model_seconds" if stage in self.MODEL_STAGES else "deterministic_seconds"] += elapsed
                if stage in self.MODEL_STAGES:
                    if isinstance(result.get("reported_tokens"), int):
                        state["metrics"]["reported_tokens"] += result["reported_tokens"]
                    else:
                        state["metrics"]["model_calls_without_usage"] += 1
                status = result["status"]
                if stage == "author" and status == "pass" and "author_outcome" in result:
                    report = result.get("author_outcome")
                    if report and report["findings"]:
                        state["open_findings"] = {
                            "receipt": event["receipt_id"], "code_digest": after,
                            "task_id": self.store.binding["task_id"],
                            "contract_digest": self.store.binding["contract_digest"],
                            "report": report,
                        }
                    if report and result["owner"] not in {"implemented", "implementation"}:
                        self._finish(state, "upstream_" + result["owner"])
                    elif report["outcome"] == "blocked" or (
                            after == before or any(
                                e.get("stage") == "author" and e.get("code_digest") == after
                                for e in state["events"][:-1])):
                        self._finish(state, "no_progress")
                    elif report and report["outcome"] == "partial":
                        if state["repairs"] >= self.policy.max_repairs:
                            self._finish(state, "repair_budget_exhausted")
                        else:
                            state["repairs"] += 1
                    else:
                        state.pop("recheck_digest", None)
                        state["stage"] = "focused"
                    self.store.save(state)
                    continue
                if status in {"capacity", "infrastructure"}:
                    state["status"] = "deferred"
                    state["reason"] = status
                elif status == "policy_violation":
                    self._finish(state, "policy_violation")
                elif status == "pass":
                    if stage == "review" and state.get("recheck_digest") == after:
                        state["metrics"]["review_recheck_acceptances"] += 1
                    if stage in {"review", "author"}:
                        state.pop("recheck_digest", None)
                    state["stage"] = {"prepare": "author", "author": "focused", "focused": "review",
                        "review_checks": "adjudicate", "review": "validation", "validation": "bundle",
                        "bundle": "done"}.get(stage, "disputed")
                    if state["stage"] == "done":
                        state.pop("open_findings", None)
                        state["status"] = "completed"
                    elif state["stage"] == "disputed":
                        self._finish(state, "review_disputed")
                elif stage == "review" and status == "rejected":
                    state["metrics"]["review_rejections"] += 1
                    state["stage"] = "review_checks"
                elif stage == "adjudicate" and status == "recheck":
                    evidence = result.get("evidence_receipts", [])
                    valid = {e["receipt_id"] for e in state["events"] if e.get("stage") in {"focused", "review_checks"}
                             and e.get("code_digest") == after and e.get("result", {}).get("status") == "pass"}
                    if (not isinstance(evidence, list) or not evidence
                            or not all(isinstance(item, str) for item in evidence)
                            or not set(evidence) <= valid
                            or state["adjudications"] >= self.policy.max_adjudications):
                        self._finish(state, "review_disputed")
                    else:
                        state["adjudications"] += 1
                        state["recheck_digest"] = after
                        state["stage"] = "review"
                elif (stage in {"focused", "review_checks", "validation"} and status == "fail"
                      or stage == "review_checks" and status == "repair_required"):
                    if state["repairs"] >= self.policy.max_repairs:
                        self._finish(state, "repair_budget_exhausted")
                    else:
                        state["repairs"] += 1
                        state["stage"] = "author"
                else:
                    self._finish(state, "review_disputed" if stage == "adjudicate" else f"{stage}_blocked")
                self.store.save(state)
            self.store.save(state)
            return state

    @staticmethod
    def _finish(state, reason):
        state["status"], state["reason"] = "blocked", reason
