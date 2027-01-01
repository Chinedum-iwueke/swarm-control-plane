"""ARM-A-005M engineering probe. Controlled input only, no model, broker or fleet config."""

import base64, gzip, json, os, queue, subprocess, sys, threading, time, re
from pathlib import Path
from decimal import Decimal
from arm_a_coverage import run
from arm_a_prepare_matched import environment, VERSION
import arm_a_supervisor as ops
from bt.institutional.arm_a_transport import vps1
from bt.institutional.arm_a_execution import PaperBook
from bt.institutional import arm_a_competency as exams
from bt.institutional.arm_a_risk import decision_intent, paper_risk_receipt
from bt.institutional.receipt import digest

SYMBOL = "ETHUSDT"
LISTING = "bybit:linear:" + SYMBOL


def require(ok, message):
    if not ok:
        raise ValueError(message)


def probe(rpc, config, commit, release):
    keys = {k: v.encode() for k, v in config["keys"].items()}
    agent = config["agent"]
    revision = digest(["engineering-control", release])
    # Arithmetic self-test for this deterministic controller, never an Astra credential.
    n = 31
    answers = dict(
        linear_pnl=str(n * 3),
        inverse_pnl="0.5",
        fee=str(n * 0.5),
        funding=str(n * 0.2),
        quantity="1.2",
        price="101.1",
        remaining=str(n - 4),
        margin="40",
        tier="5",
        one_way="2",
        cross="yes",
        index="index",
        settlement="USDT",
        minimum="no",
        reserve="reserved",
        reduce_only="no",
        reference="mark",
        stop="yes",
        rejected_exit="retain_risk_and_alert",
    )
    cert = exams.certify(
        agent,
        "engineering-probe-no-model-v1",
        revision,
        n,
        answers,
        ops.now(),
        keys["risk"],
    )
    Path("competency").mkdir()
    ops.write(Path("competency") / (revision + ".json"), dict(competency=cert))
    frames = queue.Queue(maxsize=1)

    def capture(x):
        if frames.full():
            try:
                frames.get_nowait()
            except queue.Empty:
                pass
        frames.put_nowait(x)

    def fresh(after):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            x = frames.get(timeout=40)
            data = x["receipt"]["result"]
            row = next((r for r in data["rows"] if r["listing_id"] == LISTING), None)
            if (
                row
                and set(data["inventory"].values()) == {"ok"}
                and row["stream"] == "subscribed"
                and row["state"] == "fresh"
                and row["quote"]["exchange_time"] > after
                and 0 <= ops.now() - row["quote"]["exchange_time"] < 1600
            ):
                ops.write(x["receipt"]["receipt_digest"] + ".json", x)
                return x, row
        raise TimeoutError("public market")

    with vps1() as tunnel:
        snap = exams.capture(tunnel, [SYMBOL], ops.now, keys["feed"])
        ops.write("capture.json", snap)
        listing = snap["body"]["rows"][SYMBOL]["instruments-info"][1]["result"]["list"][
            0
        ]
        env = environment(
            snap,
            [
                dict(
                    symbol=SYMBOL,
                    revision=digest(listing),
                    ask=listing["priceFilter"]["maxPrice"],
                )
            ],
            managed_cap=None,
        )["members"][SYMBOL]
        bundle = rpc(
            dict(
                certificate=digest(cert),
                revision=revision,
                environment=digest(env),
                version=VERSION,
            )
        )
        book = PaperBook("isolated.db", keys=keys, environment=env, **bundle)
        ops.write("probe.json", dict(bundle, environment=env))
        ops.write(
            "spec-validation.json",
            exams.validate_snapshot(
                snap, env, [SYMBOL], book.mandate, ops.now, keys["feed"]
            ),
        )
        threading.Thread(
            target=run,
            args=(tunnel, keys["feed"], commit, [SYMBOL], capture),
            daemon=True,
        ).start()
        original, first = fresh(0)
        book.preflight(original, ops.qualification(book), ops.now())
        start = ops.now()
        committed = rpc(original)
        frame, row = fresh(committed["finished"])
        stamp = row["quote"]["exchange_time"]
        times = dict(
            observed=first["quote"]["exchange_time"],
            requested=start,
            committed=committed["finished"],
            quote=stamp,
            refresh=ops.now(),
        )
        grant = rpc(frame)
        times["grant"] = ops.now()
        require(
            grant["frame"] == frame["receipt"]["receipt_digest"]
            and grant["parent"] == str(committed["decision"])
            and grant["dispatch_authority"] is False,
            "wrong grant",
        )
        proof = book.preflight(frame, ops.qualification(book), ops.now())
        ctx = ops.risk_context(book, book.reconcile(), frame, proof, grant)
        intent = decision_intent(grant, ctx)
        risk = paper_risk_receipt(
            book.path,
            intent=intent,
            context=ctx,
            approval=grant,
            keys=keys,
            clock=ops.now,
        )
        times["reserved"] = ops.now()
        ops.write("reservation.json", dict(risk=risk, grant=grant))
        event = book.submit(intent, risk, ops.now(), observation=original)
        times["submitted"] = ops.now()
        require(
            rpc(risk)["risk"] == risk["receipt"]["receipt_digest"], "wrong risk receipt"
        )
        events = []

        def sync(e, x):
            (pkt,) = list(book.pending())
            require(pkt["event"] == e, "local journal mismatch")
            ack = rpc(
                dict(
                    frame=x
                    if e.get("frame") and e["frame"] != grant["frame"]
                    else None,
                    packet=pkt,
                )
            )
            require(
                ack["event_id"] == e["event_id"] and not ack["dispatch_authority"],
                "wrong ack",
            )
            book.acknowledge(ack["event_id"], ack["proof"])
            events.append(e)
            print("ack", e["kind"], e.get("gate"), e["quantity"], flush=True)

        sync(event, None)
        for _ in range(12):
            if event["kind"] in ("closed", "expired", "veto"):
                break
            x, current = fresh(stamp)
            stamp = current["quote"]["exchange_time"]
            updated = book.tick(
                ops.now(),
                x,
                connected=True,
                journal_ok=not list(book.pending()),
                quota_ok=True,
                manual_stop=bool(Decimal(event["quantity"]) and not event["halt"]),
                qualification=ops.qualification(book),
            )
            if updated:
                event = updated
                sync(event, x)
        replay = rpc(dict(replay=True))
        require(
            replay["journal"] == events and replay["digest"] == digest(events),
            "remote journal mismatch",
        )
        ops.write("replay.json", replay)
        state = PaperBook(
            "isolated.db", keys=keys, environment=env, **bundle
        ).reconcile(shutdown=True)
        require(not ops.exposed(state) and not list(book.pending()), "unsettled")
        kinds = [e["kind"] for e in events]
        report = dict(
            engine=commit,
            release=release,
            mandate=book.mandate,
            grant=grant["frame"],
            risk=risk["receipt"]["receipt_digest"],
            journal=digest(events),
            times=times,
            kinds=kinds,
            fees=state["fees"],
            net=state["net"],
            funding=state["funding"],
            equity=state["book"]["equity"],
            quantity=state["quantity"],
            fills=[
                dict(price=e["fill_price"], qty=e["fill_quantity"], at=e["observed_ms"])
                for e in events
                if Decimal(e["fill_quantity"])
            ],
            performance=False,
            order_rights=False,
        )
        ops.write("result.json", report)
        print(json.dumps(report))
        require(
            "working" in kinds
            and "halt" in kinds
            and kinds[-1] == "closed"
            and len(report["fills"]) >= 2,
            "no certified round trip",
        )


def main():
    os.umask(0o077)
    folder, release = sys.argv[1:]
    require(
        re.fullmatch(r"/tmp/arm-cert\.[a-zA-Z0-9]+", folder)
        and re.fullmatch("[a-f0-9]{40}", release)
        and not list(Path.cwd().iterdir()),
        "empty probe directory and pinned release required",
    )
    commit = ops.pinned_commit()
    with subprocess.Popen(
        [
            "ssh",
            "-oBatchMode=yes",
            "-oStrictHostKeyChecking=yes",
            "vm2",
            "bash",
            folder + "/commission_container.sh",
            commit,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as proc:

        def rpc(payload=None):
            if payload:
                proc.stdin.write(
                    base64.b64encode(
                        gzip.compress(
                            json.dumps(payload, separators=(",", ":")).encode(), 1
                        )
                    )
                    + b"\n"
                )
                proc.stdin.flush()
            line = proc.stdout.readline()
            require(line, "VM2 isolated process stopped")
            return json.loads(line)

        try:
            probe(rpc, rpc(), commit, release)
        finally:
            proc.stdin.close()


if __name__ == "__main__":
    main()
