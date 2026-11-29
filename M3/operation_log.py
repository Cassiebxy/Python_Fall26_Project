"""Append committed PetStay operations from one background thread."""

import json
import sys
from contextlib import contextmanager
from pathlib import Path
from queue import Queue
from threading import Thread


LOG_FILE = Path(__file__).resolve().with_name("petstay_operations.jsonl")
_STOP = object()


def _write_events(events, log_file):
    try:
        while True:
            event = events.get()
            if event is _STOP:
                return
            operation, booking_id = event
            record = {"op": operation, "booking_id": booking_id}
            log_file.write(json.dumps(record) + "\n")
    except OSError as error:
        print(f"Could not write the PetStay operation log ({error}).", file=sys.stderr)
        # Drain queued events after a log failure so the queue cannot grow indefinitely.
        while events.get() is not _STOP:
            pass


@contextmanager
def operation_log(path=LOG_FILE):
    """Provide an event callback until all producers have stopped."""
    events = Queue()
    with open(path, "a", encoding="utf-8", buffering=1) as log_file:
        writer = Thread(target=_write_events, args=(events, log_file), name="operation-log")
        writer.start()
        try:
            yield events.put
        finally:
            events.put(_STOP)
            writer.join()
