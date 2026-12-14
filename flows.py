"""Flow records and bounded in-memory stores (webhook and proxy kept separate)."""
import threading
import uuid
from collections import deque

MAX_FLOWS = 200


def new_flow_id() -> str:
    return uuid.uuid4().hex[:8]


class FlowStore:
    def __init__(self, maxlen: int = MAX_FLOWS):
        self._d = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def add(self, flow: dict) -> None:
        with self._lock:
            self._d.appendleft(flow)

    def get(self, flow_id):
        with self._lock:
            return next((f for f in self._d if f.get("id") == flow_id), None)

    def update(self, flow_id, **fields):
        with self._lock:
            for f in self._d:
                if f.get("id") == flow_id:
                    f.update(fields)
                    return f
        return None

    def list(self) -> list:
        with self._lock:
            return list(self._d)

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


webhook_flows = FlowStore()
proxy_flows = FlowStore()


def webhook_flow(entry: dict) -> dict:
    """Wrap a captured webhook request as a flow with a synthetic 200 response."""
    entry.update(
        source="webhook",
        protocol=entry.get("scheme") or "http",
        response={"status": 200, "headers": {}, "body": "", "duration_ms": 0, "truncated": False},
        ws_messages=[],
        intercept=None,
    )
    return entry
