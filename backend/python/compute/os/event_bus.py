"""
OS Event Bus Module for PERSEPHONE OS v2.0.
Implements thread-safe reactive event dispatch indexed by `run_id` with explicit
subscriber exception capture and recovery (no silent exception swallowing).
"""
from typing import Dict, List, Any, Callable, Optional
from collections import deque
import threading
import time
from backend.python.compute.os.contracts.events import EventContract


class OSEventBus:
    """
    Reactive Event Bus for PERSEPHONE OS.
    Dispatches state-change events across planes, indexes by `run_id`, and records
    any subscriber callback errors rather than silently discarding them.
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(OSEventBus, cls).__new__(cls)
                cls._instance._subscribers = []
                cls._instance._event_log = deque(maxlen=4000)
                cls._instance._subscriber_errors = deque(maxlen=500)
            return cls._instance

    def subscribe(self, callback: Callable[[EventContract], None]):
        """Subscribes an observer callback to the event stream."""
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[EventContract], None]):
        """Removes a previously registered subscriber callback."""
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def publish_event(
        self,
        event_type: str,
        plane: Any,
        agent_name: str,
        payload: Dict[str, Any],
        run_id: str = "RUN-DEFAULT",
        parent_event_id: str = None
    ) -> EventContract:
        """Publishes an event, dispatches it to subscribers, and records any subscriber errors."""
        plane_val = plane.value if hasattr(plane, "value") else str(plane)
        event = EventContract(
            run_id=run_id,
            event_type=event_type,
            plane=plane_val,
            agent_name=agent_name,
            payload=payload,
            parent_event_id=parent_event_id,
        )

        with self._lock:
            self._event_log.append(event)
            subs = list(self._subscribers)

        for sub in subs:
            try:
                sub(event)
            except Exception as err:
                err_record = {
                    "run_id": run_id,
                    "event_id": event.event_id,
                    "event_type": event_type,
                    "subscriber": getattr(sub, "__name__", repr(sub)),
                    "error_type": type(err).__name__,
                    "message": str(err),
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
                with self._lock:
                    self._subscriber_errors.append(err_record)

        return event

    def emit(
        self,
        event_type: str,
        plane: Any,
        agent_name: str,
        payload: Dict[str, Any],
        run_id: str = "RUN-DEFAULT",
        parent_event_id: str = None
    ) -> EventContract:
        """Alias for publish_event."""
        return self.publish_event(
            event_type=event_type,
            plane=plane,
            agent_name=agent_name,
            payload=payload,
            run_id=run_id,
            parent_event_id=parent_event_id,
        )

    def get_events(self, run_id: str = None, limit: int = 100) -> List[Dict[str, Any]]:
        """Retrieves recent events, optionally filtered by run_id."""
        with self._lock:
            events = list(self._event_log)

        if run_id:
            events = [e for e in events if e.run_id == run_id]

        return [e.to_dict() for e in events[-limit:]]

    def get_subscriber_errors(self, run_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Returns recorded subscriber callback exceptions (optionally filtered by run_id)."""
        with self._lock:
            errs = list(self._subscriber_errors)
        if run_id:
            errs = [e for e in errs if e["run_id"] == run_id]
        return errs

    def clear(self):
        """Clears in-memory event logs and recorded subscriber errors."""
        with self._lock:
            self._event_log.clear()
            self._subscriber_errors.clear()
