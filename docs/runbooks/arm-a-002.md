# ARM-A-002 public coverage and attention

Implemented on local review branches on 2026-12-26. The first product is
Bybit USDT linear perpetuals. Spot remains available under separate mandates.
No deploy, agent startup, private venue API, order or capital authority.

## Boundary and operation

Follow [VPS1 admission](vps1-execution-host-bootstrap.md). Only VPS1 provides
venue egress. Bulletproof on VM1 opens two private Unix sockets via the pinned
SSH alias vps1, checks the remote hostname and verifies TLS for the fixed
public Bybit hosts. Losing that path must never redirect traffic locally.
Stop and restart the collector after SSH loss. Do not copy venue credentials.
VM2 registers evidence, validates signatures and serializes attention by agent.

Use one clean, reviewed Bulletproof checkout. Pin its full commit on the
backend in ARM_A_BULLETPROOF_COMMIT. Provision a separate random signing key
of at least 32 bytes as protected text on the producer and the verifier
(ARM_A_SIGNING_KEY_FILE). The publisher needs SWARM_API_URL and a protected
ARM_A_PUBLISH_TOKEN_FILE. Keep the signing key and publisher token separate.
Check Alembic ancestry and apply ae002ace0002 after ae001ace0001. Resolve
other branches from a3d5e8b16f04 before any integrated deployment.

After review, pipe the producer's JSON lines to the existing registry using
the worker relay. Example with paths supplied by the operator environment:

```bash
set -o pipefail
cd "$BULLETPROOF_ROOT"
PYTHONPATH=src .venv/bin/python scripts/arm_a_coverage.py \
    --key-file "$ARM_A_SIGNING_KEY_FILE" --watch BTCUSDT |
    "$HERMES_ROOT/worker/.venv/bin/python" "$HERMES_ROOT/worker/scripts/arm_a_publish.py"
```

Use --once without --watch for a bounded REST observation. The collector
refreshes inventory every minute and starts another broad quote scan five
seconds after the previous scan finishes. Up to 100 watched perpetuals
share a single stream. A new full ticker image is required on reconnect
and every minute. Cross-sequence jumps alone do not establish missing
per-symbol deltas. A regression, explicit predecessor mismatch or disconnect
invalidates the stream. Missing or ambiguous pages preserve prior inventory
and block freshness. Removed means absent from a completed listing scan.
Availability of venue lifecycle states is limited by the public listing API.
See Bybit [inventory](https://bybit-exchange.github.io/docs/v5/market/instrument)
and [ticker streams](https://bybit-exchange.github.io/docs/v5/websocket/public/ticker).

## Founder API

Use the existing founder channel under /v1/arm-a. All work remains in standby.

- Preview and confirm exactly one of bybit_linear_perpetual or bybit_spot.
  Use a USDT symbol array. Existing spot approvals retain their digest.
  Include snapshot permission. The same symbol never authorizes both markets.
- GET /coverage returns counts at observation, inventory health and age.
  GET /coverage/listings accepts product, offset, limit and receipt. Pin receipt
  across pages. Read high-volume frames through these routes or by exact
  quantitative receipt ID. The general registry list excludes these frames.
- POST /{agent_id}/attention with the approved digest in mandate, positions
  as a list of listing IDs, horizon_ms, optional nominations and priorities,
  and view (summary, bars, depth, funding or all). Example listing ID:
  `bybit:linear:BTCUSDT`. Positions here are explicit rehearsal inputs.
  Replace them with reconciled account state before connecting a runtime.
  Depth shows top-of-book size. Bars are sampled one-minute midpoint OHLC,
  with the latest bucket still forming. They are not exchange trade candles.
- Set follow true to reevaluate on signed frame arrival, including quiet scans.
  A new watch with follow false disables this. Changing the approved mandate
  also stops the previous watch. One outstanding review per identity, eight
  listings per batch, five seconds maximum queue age, and the earlier of
  quote, forecast or mandate expiry apply. Open positions take priority.
  Review batches consume the attention call allowance without invoking a model.
- POST the returned wake digest as the sole field wake to record completion
  and latency. GET the same path with after for append-only replay. Interruptions
  invalidate affected reviews. Every result denies orders and model invocation.

## Verification and recovery

Bulletproof 7dc2105ddcb776be2202b285d6c68ad59a1c1e83. Live public observation
2026-12-26 02:24:40 UTC, signed receipt
`457b0af1a375897e3153bed2643f645801e374f89228f46b946451dbe9a71fbb`.
The initial VM1 direct request returned 403. Verified VPS1 returned 200.
All four category scans succeeded. Observed 2,194 listings, including 840
fresh USDT perpetuals, one subscribed stream and 376 fresh USDT spot pairs.
The remaining 978 listings were excluded. These counts describe one frame.
Exact replay twice through the publisher and isolated Hermes API returned
the original digest. Test authentication was overridden for this isolated
relay test. No production registration or sustained feed claim.

45 Bulletproof and 81 backend tests passed, zero failures or skips. Backend
reported one TestClient deprecation warning. Ruff checks passed. Cases cover
new listings, missing pages, halts, removal, skew, rate limits, disconnects,
quiet rotation, concurrent requests, burst bounds, expiry and migration reversal.
Synthetic review latency was 150 ms against a 700 ms horizon. No model latency
was measured. Full suites and a sustained production soak remain open.

To repeat, run Bulletproof tests test_arm_a_coverage, test_institutional_producers,
test_exec003_venue_identity and test_exec011_venue_telemetry with PYTHONPATH=src.
Run tests/test_arm_a_coverage.py directly to emit the synthetic ARM_A_REPLAY
file. For the backend use a disposable ARM_A_TEST_SOCKET, test settings and
the replay file. ARM_A_OBSERVATION optionally points at a private directory
with frame.json, commit and test-key from a bounded observation. Run backend
pytest on test_arm_a, test_founder_channel_contracts, test_quantitative_receipts,
test_venue_identity_registry and test_execution_telemetry.

Stop the publisher and collector on errors. Retain failed observations and
audit history. Roll back the application with the tables intact. A schema
downgrade removes the frame index and attention history. Only exercise it on
a disposable database or after verified archival. The sampled JSON frame was
about 1.4 MiB. Size storage and define archival and retention before sustained
publication. Obtain control-plane and Bulletproof maintainer review before
merge and operational review before pilot activation. ARM-A-003 remains required.
