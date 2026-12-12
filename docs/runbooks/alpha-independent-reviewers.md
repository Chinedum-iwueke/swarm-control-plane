# Independent Alpha Strategy Reviewers

The two signed packages reuse `alpha002_bootstrap.py`; they do not reuse the
AGT-006 pilot's synthetic review completion. Each package permits only one review
capability, risk-zero strategy-review tasks, and read-only Bulletproof access.
Profiles use separate agent, package and context identities. Shared provider/model
dimensions remain explicitly declared; this is not proof of independent reasoning.

After the reviewed source is merged, provision identities from VM1 using the
protected operator environment. No existing executor credentials are rotated.

```bash
sudo bash <<'ROOT'
set -euo pipefail
set -a
source /etc/invariance-swarm/pilot-operator.env
set +a
cd /home/omenka/Projects/swarm-control-plane
commit="$(git rev-parse HEAD)"
for role in spec causality; do
  state="/etc/invariance-swarm/alpha-${role}-reviewer-state.json"
  worker/.venv/bin/python worker/scripts/alpha002_bootstrap.py \
    --package "vm1-alpha-${role}-reviewer" \
    --state "$state" \
    --environment "/etc/invariance-swarm/alpha-${role}-reviewer.env" \
    --source-commit "$commit"
done
ROOT
```

Install and start the services before creating evaluator profiles so the agent
registry contains a concrete runtime heartbeat:

```bash
sudo bash worker/systemd/install-alpha-reviewers.sh --start

sudo bash <<'ROOT'
set -euo pipefail
set -a
source /etc/invariance-swarm/pilot-operator.env
set +a
cd /home/omenka/Projects/swarm-control-plane
for role in spec causality; do
  worker/.venv/bin/python worker/scripts/alpha_strategy_reviewer_profile.py \
    --state "/etc/invariance-swarm/alpha-${role}-reviewer-state.json" \
    --role "$role" \
    --provider openai \
    --model-family codex
done
ROOT
```

Provider/model declarations must match the configured reviewer runtime. Profile
registration refuses an unattested runtime and fails on a different package,
capability, context or inactive identity. These commands do not approve strategy
code, admit data, execute backtests or issue an independent-review receipt. Actual
closure requires authenticated leased tasks, immutable typed verdicts and receipt
replay through the deployed control plane.

## Inventory Recovery Boundary

The current native inventory's 10,000-object shard size leaves interrupted runs
below that threshold with progress only, not reusable receipts. Do not describe
progress logs as checkpoints. Native recovery must durably retain completed object
metadata and bind it to source/configuration and unchanged file identity; changed
files require revalidation. A full-root receipt still requires complete traversal,
including additions and deletions. Routine discovery should consult the catalog;
selected-window admission remains distinct from inventory metadata.
## Supervised Service Installation

After both identities are provisioned, install the template:

```bash
sudo bash worker/systemd/install-alpha-reviewers.sh
```

Installation validates root-owned mode-0600 identity environments, distinct slugs
and non-symlink runtime paths. It does not start or enable units by default. Once
reviewed worker source is installed, use `--start` to explicitly enable both roles.
Each role (including the separately provisioned method adjudicator) has an
isolated writable Codex runtime. A root-owned link to
`/var/lib/invariance-swarm/codex-discovery-runtime/auth.json` resolves inside
the read-only watcher directory. The sticky runtime directory prevents the
worker from replacing the link. Do not bind mount the file: that pins an old
inode after atomic credential rotation. New Codex invocations pick up the new
file without a service restart; an already running invocation may cache its login.
For one-time migration, drain and stop provisioned reviewer instances before
installation and restart them afterwards. The installer refuses nonempty local
credentials or unexpected links and does not enable the adjudicator.
The shared
source is owned, refreshed and actively authenticated by the Codex auth watcher;
reviewers must not use the legacy unmanaged `codex-worker` credential. No
credential is copied or rotated by the reviewer installer. Limits are 2 GiB hard memory, 1 GiB
memory-pressure threshold, one CPU worth of quota and 128 tasks per reviewer.
The shared native engine and credentials remain read-only; only disposable
workspace/worktree bookkeeping and retained logs are writable. Add both unit
instances to fleet-probe monitoring before declaring operational closure.
