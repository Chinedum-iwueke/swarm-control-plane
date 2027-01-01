"""Offline VM1 allocation investigation. No provider invocation or trading APIs."""

import argparse, json, os
from pathlib import Path
from bt.institutional.arm_risk_allocation import compare
from bt.institutional.receipt import digest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def exercise(case, choice, commit, sign):
    report = compare(case)
    if not report["methods"][choice["selected"]].get("feasible"):
        raise ValueError("infeasible selection")
    if (
        not choice["alternative"] in report["methods"]
        or choice["selected"] == choice["alternative"]
    ):
        raise ValueError("distinct alternative required")
    payload = dict(engine=commit, inputs=case, report=report, choice=choice)
    return dict(
        payload=payload, signature=sign(digest(["allocation", payload]).encode()).hex()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("--choice", type=Path)
    args = parser.parse_args()
    case = json.loads(args.case.read_bytes())
    if args.choice is None:
        print(json.dumps(compare(case), allow_nan=False))
        return
    key = Path(os.environ["ARM_RISK_ROLE_KEY_FILE"])
    if os.environ["ARM_RISK_ROLE"] != "architect" or key.stat().st_mode & 0o077:
        raise PermissionError("private architect key required")
    sign = Ed25519PrivateKey.from_private_bytes(
        bytes.fromhex(key.read_text().strip())
    ).sign
    print(
        json.dumps(
            exercise(
                case,
                json.loads(args.choice.read_bytes()),
                os.environ["ARM_A_BULLETPROOF_COMMIT"],
                sign,
            ),
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
