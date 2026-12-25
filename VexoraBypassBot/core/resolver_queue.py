"""Bound concurrent resolver work and reject excess queued requests."""
from __future__ import annotations

import asyncio
from weakref import WeakKeyDictionary

from VexoraBypassBot.bypass.checker import direct_link_checker

MAX_CONCURRENT_RESOLVERS = 8
MAX_QUEUED_RESOLVERS = 32


class ResolverQueueFull(Exception):
    """Raised when the resolver queue is at capacity."""

    def __init__(self) -> None:
        super().__init__("Resolver is busy; please retry shortly.")


class _ResolverState:
    def __init__(self) -> None:
        self.semaphore = asyncio.Semaphore(MAX_CONCURRENT_RESOLVERS)
        self.in_flight = 0


_states: WeakKeyDictionary[asyncio.AbstractEventLoop, _ResolverState] = (
    WeakKeyDictionary()
)


def _state_for(loop: asyncio.AbstractEventLoop) -> _ResolverState:
    state = _states.get(loop)
    if state is None:
        state = _ResolverState()
        _states[loop] = state
    return state


async def resolve_link(url: str, onlylink: bool = False):
    """Resolve a URL under the process-wide concurrency and queue limits."""
    state = _state_for(asyncio.get_running_loop())
    max_in_flight = MAX_CONCURRENT_RESOLVERS + MAX_QUEUED_RESOLVERS
    if state.in_flight >= max_in_flight:
        raise ResolverQueueFull()

    state.in_flight += 1
    try:
        async with state.semaphore:
            return await direct_link_checker(url, onlylink)
    finally:
        state.in_flight -= 1
