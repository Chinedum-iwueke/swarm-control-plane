import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from swarm_worker.api_client import ConnectionError, ServerError, ConflictError, AuthenticationError
from swarm_worker.executors.alpha_method_design import method_heartbeat, LeaseLost


@pytest.mark.asyncio
async def test_overlap_and_transient_retry():
    expiry = datetime.now(timezone.utc) + timedelta(minutes=1)
    send = AsyncMock(side_effect=[ConnectionError(), expiry, expiry])
    pulse = method_heartbeat(send, expiry, expiry)
    await asyncio.gather(pulse({'stage':'method_episode'}), pulse({'current_step':'read'}))
    assert send.await_count == 2
    await pulse({'stage':'native_diagnosis'})
    assert send.await_count == 3


@pytest.mark.asyncio
@pytest.mark.parametrize('error', [ConflictError, AuthenticationError, asyncio.CancelledError, ServerError])
async def test_renewal_stops_on_rejection_or_exhaustion(error, monkeypatch):
    monkeypatch.setattr(asyncio, 'sleep', AsyncMock())
    expiry = datetime.now(timezone.utc) + timedelta(minutes=1)
    send = AsyncMock(side_effect=error)
    pulse = method_heartbeat(send, expiry, expiry)
    with pytest.raises(LeaseLost if error is ServerError else error):
        await pulse({})
    with pytest.raises(LeaseLost):
        await pulse({})
    assert send.await_count == (3 if error is ServerError else 1)


@pytest.mark.asyncio
async def test_expired_lease_cannot_be_extended_locally():
    now = datetime.now(timezone.utc)
    send = AsyncMock()
    with pytest.raises(LeaseLost):
        await method_heartbeat(send, now + timedelta(minutes=1), now)({})
    send.assert_not_awaited()
