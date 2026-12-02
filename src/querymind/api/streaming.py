"""Server-sent events: progress steps from a worker thread to a browser that may stop listening."""

from __future__ import annotations

import json
import queue
import threading
from collections.abc import AsyncIterator, Callable
from typing import Any

from fastapi.concurrency import run_in_threadpool


class ClientGone(Exception):
    """The browser stopped listening (Stop, or the page closed): the work ends at its next step."""


def step_sender(events: queue.Queue[Any], gone: threading.Event) -> Callable[[Any], None]:
    """A progress callback that passes each step to the stream, or ends the work once the client
    has gone, so no further model calls are made for an answer nobody will see."""

    def send(step: Any) -> None:
        if gone.is_set():
            raise ClientGone
        events.put(("step", step))

    return send


async def sse_events(events: queue.Queue[Any], gone: threading.Event) -> AsyncIterator[str]:
    """The stream's events as server-sent-event text, until `None`. When the client disconnects the
    server closes this generator, and `gone` tells the work to stop."""
    try:
        while (item := await run_in_threadpool(events.get)) is not None:
            kind, data = item
            yield f"event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"
    finally:
        gone.set()
