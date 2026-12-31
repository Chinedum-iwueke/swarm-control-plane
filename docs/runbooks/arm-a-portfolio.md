# ARM-A-005I through 005L · Experimental paper portfolios

## Configure a new mandate

In Mission Control, select the agent and open Configure objective. Start with
complete experimental settings, a fresh portfolio ID and the reviewed engine
revision. Select one-way or hedge mode and a maximum number of legs.
One-way permits different directions on different symbols. Close a symbol
before reversing. Hedge mode can hold both sides of one contract.
Same-side fills share a weighted entry price. One intent works at a time.

Leverage defaults to 1×. A whole-number setting up to 150× applies across
the account, subject to each symbol's qualified tier. Above 1×, preview and
choose **Approve leverage for preview**. Check identity, multiplier, gross
limit and digest. Confirm the founder mandate separately using the same
compiled settings and digest. Editing the mandate requires a fresh preview.
Approval cannot amend an active book or start the worker.

For example, a 5,000 virtual USDT One-Step account at 3× has a 15,000 USDT
gross ceiling before margin and fees. The absolute equity floor remains
4,600 USDT and the daily allowance remains 200 USDT. The combined low-cap
limit remains 250 USDT. Unknown classifications count toward this ceiling.
[One-Step review requirements](arm-a-experiment.md#one-step-evaluation-replay-on-public-prices)
still apply. Slot five manages its own allocations. Generalists retain
their approved caps. Registered Architect policies remain at 1×. Research-first
admission and existing signed mandates stay unchanged.

## Accounting and protection

VM1 verifies VPS1 marks for every open listing and projects risk before
reservation and again at fill. Gross sums absolute values, net sums signed
values. Equity includes realized and floating P&L less fees and signed
funding. Initial margin reserves gross divided by leverage plus closing fees.
Maintenance uses each contract's gross tier, deduction and closing fees.
Opposing legs get no margin credit. Cross collateral only.

Funding uses the first observed public rate across each UTC settlement
boundary. Missed intervals reserve the cap and flag uncertainty. This is a
proxy for settlement. A missing midnight anchor also blocks new exposure.
At equity at or below maintenance, protection latches and drains positions
using fresh depth and simulated latency. Stale legs wait for quotes while
other legs can close. There is no guarantee of an immediate exit or a
specific liquidation price. The simulation omits exchange-specific partial
liquidation ladders, bankruptcy settlement and automatic deleveraging.
See Bybit's [initial margin](https://www.bybit.com/en/help-center/article/Initial-Margin-USDT-Contract)
and [liquidation process](https://www.bybit.com/en/help-center/article/UTA-Trading-Rules-Liquidation-Process).

## Release and verification

Pair the VM1 worker and Bulletproof checkout with the VM2 backend and Mission
Control. Compare the two arm_a_portfolio.py and arm_a_onestep.py copies.
Require independent Q06 requalification for changed Architect engine identity.
Pin ARM_A_PORTFOLIO_COMMIT and ARM_A_BULLETPROOF_COMMIT to the same full
reviewed engine revision on VM2. Slot six also requires ARM_A_ONE_STEP_COMMIT.
Check competency, automatic spec validation, independent watchdog, fresh
VPS1 frames, journal acknowledgements and reconciliation before Start.

For an offline replay, set ARM_A_PORTFOLIO_REPLAY to a private temporary
JSON path in both test environments. Run Bulletproof tests/test_arm_a_execution.py
with -k portfolio first, then backend tests/test_arm_a_portfolio.py.
VM2 checks event schema, ledger arithmetic and transitions against the VM1
fixture. This synthetic check does not exercise a deployed service or
establish agent performance.
