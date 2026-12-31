# Q02D and Q03 blind Risk Architect examinations

These are research-only commands. They have no execution adapter, policy write,
allocation or promotion permission. Do not reuse a grading directory or identity.
Use Python 3.11 on VM1 and Python 3.10+ on VM2. Keep the private directories
mode 0700. Set umask 077 and disable bytecode generation.

## Prepare and freeze

1. On VM1, use the Bulletproof data environment with pandas and pyarrow.
   Run `python worker/scripts/arm_risk_history.py /path/to/BTCUSDT.parquet >archive.json`.
   Pin the canonical source digest independently. The importer requires ordered
   BTCUSDT one-minute UTC opens, valid OHLC and whole-cent daily prices. It drops
   incomplete days. Transfer only the reduced archive to VM2 for this study.
2. Stage the identical read-only code directory on both machines with
   arm_risk_blind.py, arm_risk_trial.py, arm_risk_references.py, arm_risk_methods.py,
   disc010_reason.py, disc010_science.py and disc010_publish.py from worker/scripts,
   and swarm_worker/__init__.py and swarm_worker/model_lane.py from worker/src.
   Add this directory to PYTHONPATH. On VM2 only, place arm_risk_blind_exam.py
   and arm_risk_blind_audit.py from backend/app/services in the grader directory.
3. In a new isolated VM1 state directory run `python -B /run/exam/arm_risk_blind.py init`.
   Transfer identity.json as peer.json to VM2. Run
   `python -B arm_risk_blind_exam.py freeze` on VM2. Record the printed plan
   digest and both public identities independently. Keep sealed.json,
   commitment, archive.json, grading logic and future batches away from VM1.
   Return VM2 identity.json as peer.json and batch-0.json to VM1.

## Run, close and verify

Use the [Q02C isolation and credential setup](arm-risk-retrieval.md#isolated-pilot).
Check the expiry of the dedicated provider-capacity-read grant and identity
before freezing. Keep identity enforcement on. Each new pilot requires its
own budget authorization. This protocol caps the pilot at 36 subscription
calls, 45 seconds per inference and 50 internal cents per reservation.
Use the pinned Astra model, the qualification permit endpoint, isolated
temporary homes and no execution credentials.

For rounds 0, 1 and 2 in order, run
`python -B /run/exam/arm_risk_blind.py run PLAN ROUND` on VM1. Copy only the
cumulative ledger directory to VM2. On VM2 run
`python -B arm_risk_blind_exam.py advance PLAN ROUND`. The grader checks each
signature, input digest, reservation and chronology before issuing the next
batch. Transfer only that batch back. Each earlier round is locked before
future evidence is released. Failed model jobs remain in the result.
Inspect the failure before continuing the same batch. A reservation with no
signed result blocks automatic replay. Never delete it or substitute a job.

After the third round run
`python -B arm_risk_blind_audit.py PLAN VM1_PUBLIC_KEY VM2_PUBLIC_KEY` on VM2
using the original external pins. The verifier independently enumerates
feasible lots, reconstructs every time cutoff, checks signed batches and
replays the score. Preserve the VM2 evidence directory. Export only the
signed report and public identity pins. A copied key alone cannot establish
the identity of a signer.

## Interpretation

Q02D uses synthetic desk policies, including deceptive and conflicting records.
Both arms see the working index and can select a stress calculation. Search
also sees a catalog and selects up to three documents from eight. The second
session sees only the selected bodies. A correct capacity requires the right
action, whole-cent size and basis. Applicability checks citation and selection
separately. This contrast measures access plus selection. It cannot isolate
the causal value of search from the additional information supplied.

Q03 selects three severe days and one quiet day more than 90 archive rows
apart. A shock day is selected by prior close to low loss. The three forecast
cutoffs are immediately before the event, immediately after it, and after
the first qualifying recovery close within seven days or the seventh close.
A stage contains only relative daily bars completed at that cutoff. No dates,
absolute prices, future targets or company trading data reach the model.
A recognition flag excludes the entire window from the sensitivity report.
Recognition is self-reported. The scenarios are deliberately enriched for
stress and cannot estimate unconditional forecast coverage. Breach counts
use hypothetical long-sleeve price excursions, without trading costs or fills.
