"""VM2 timer. A changed verdict is journaled, never acted on automatically."""

from app.api.routes.arm_risk_validation import checkpoint
from app.db.session import SessionLocal

if __name__ == "__main__":
    with SessionLocal() as db:
        print(checkpoint(db))
