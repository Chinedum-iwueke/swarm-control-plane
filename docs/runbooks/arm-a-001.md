# ARM-A-001 standby roster and mandate approval

Local evidence, 2026-12-26. Base d281a1f. No deployment or pilot authorization.

## Founder workflow

Use the existing founder channel on all routes under `/v1/arm-a`.

1. POST `/roster` with a unique lowercase identity, slot 1 through 5 and
   virtual USDT balance in cents. GET `/roster` returns each identity's
   independent session, context and journal IDs, and its latest approval.
   These are reserved namespaces. No runtime sessions or accounts are opened.
2. POST `/{agent_id}/preview` with the Objective fields in the API schema.
   The example in `backend/tests/test_arm_a.py` is synthetic. Use plain English
   such as “For 30 days explore short-term trades and aim for positive daily
   net P&L.” The initial grammar accepts explore, study or evaluate, optional
   duration in whole UTC days and an optional positive daily net goal.
   A 422 asks for missing fields or clarification. This version restricts
   exploration to unlevered Bybit USDT spot and windows up to 365 days.
   Symbols and model versions still need runtime qualification.
3. Review every term and the interpretation. POST the entire unchanged
   preview including its SHA-256 digest to `/{agent_id}/confirm`. Review a
   fresh preview after a 409. Each amendment supersedes the current approval
   immediately and preserves its predecessor. The founder channel authenticates
   the caller. The digest binds the contents and confers no authority on its own.

Expiry is evaluated on read. Unknown or open risk requires continued monitoring
until reconciliation. This packet has no scheduler, balance mutations, fills,
daily ledger or monitoring loop. It cannot activate agents or issue orders.
Before connecting a runtime, gate activation on venue and risk qualification,
preserve outstanding obligations across amendments and record all days including
flat days in the journal. Live simultaneous activation remains untested.

## Verification

From backend with test settings and a disposable password file configured,
run `python -m pytest -q tests/test_arm_a.py tests/test_founder_channel_contracts.py`.
Set ARM_A_TEST_SOCKET to a disposable PostgreSQL Unix socket directory for the
second run. Tests create and remove isolated schemas in the postgres database.

- SQLite and isolated PostgreSQL 16 each passed 22 tests with zero failures
  and zero skips. One Starlette TestClient deprecation warning per run.
- Concurrent confirmations of different proposals for one identity produced
  one 201, one 409 and one stored approval. PostgreSQL rejected an attempted
  update. Upgrade and downgrade ran per fixture. Coverage includes a sixth
  identity, cross-identity confirmation, stale digests, expiry and open risk.
- Ruff passed on new Python files. Alembic reported one head, ae001ace0001.
  Removed the empty local alembic package marker that shadowed the installed
  library during initial test collection. An earlier sandboxed client run
  stalled. Completed both runs outside that sandbox.
- Full suite, full migration chain and integrated Mission Control branch
  remain unverified. Reconcile concurrent migration heads before integration.

## Rollback and review

Disable the router or restore the previous application while retaining both
tables. Archive and verify the approval chain before any schema removal.
Downgrade to a3d5e8b16f04 only on an isolated branch database with no other
dependent migrations. It drops the roster, approvals and immutability triggers.
Obtain control-plane and Bulletproof maintainer review before merge. Independent
risk and operational review remain required before a timed paper pilot.
