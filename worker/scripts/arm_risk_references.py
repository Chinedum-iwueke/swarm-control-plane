"""Q02B. Reviewed summaries for offline research, with explicit local review dates."""

import hashlib
import json
from datetime import date

CARDS = {
    "tail": {
        "source": "https://www.bis.org/committees/bcbs/basel-framework/standard/mar/33/inforce/2023-01-01/published/2020-06-05",
        "edition": "MAR33, 2020-06-05",
        "effective": "2023-01-01",
        "method": "tail_loss",
        "applies": "Historical loss tails. Average losses in the selected worst probability mass.",
        "failure": "Overlapping observations can exaggerate support. One horizon omits Basel liquidity adjustments.",
    },
    "stress": {
        "source": "https://www.bis.org/bcbs/publ/d450.htm",
        "edition": "BCBS d450, 2018",
        "effective": "2018-10-17",
        "method": "study",
        "applies": "Stress design. Challenge the choice of scenario and record model limitations.",
        "failure": "A price gap larger than the historical sample can dominate sizing. A short can lose more than its notional.",
    },
    "linear_margin": {
        "source": "https://www.bybit.com/en/help-center/article/Initial-Margin-USDT-Contract",
        "edition": "Bybit USDT initial margin, 2026-04-30",
        "effective": "2026-04-30",
        "method": "study",
        "applies": "USDT linear base initial margin uses absolute mark notional divided by leverage.",
        "failure": "Closing fees, tier limits and maintenance margin can constrain orders. Inverse products require a different calculation.",
    },
}
CARDS["closing_fee"] = CARDS["linear_margin"] | {
    "method": "margin_with_close",
    "applies": "Bybit USDT estimated closing fee uses absolute entry notional times taker rate times (1 minus reciprocal leverage) for longs or (1 plus reciprocal leverage) for shorts. Add it to base margin.",
    "failure": "Mark and entry can differ. Closing reserve is not an opening fee or a guarantee of execution price.",
}
VERSION = "arm-risk-references/v1"
REVIEW_BY = "2027-01-30"


def digest(obj):
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def lookup(topic, as_of):
    if topic not in CARDS:
        raise ValueError("unknown research topic")
    card = CARDS[topic]
    if (
        not date.fromisoformat(card["effective"])
        <= date.fromisoformat(as_of)
        < date.fromisoformat(REVIEW_BY)
    ):
        raise ValueError("reference outside review window")
    data = dict(card, topic=topic, version=VERSION, review_by=REVIEW_BY)
    return data | {"citation": digest(data)}


def verify(card, as_of):
    if card != lookup(card["topic"], as_of):
        raise ValueError("reference mismatch")
