"""Check the operation log through the real TCP server and a normal shutdown."""

import ast
import json
import select
import signal
import socket
import subprocess
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from protocol import decode_message, encode_message


TIMEOUT = 5
CHECK_IN = "2026-12-01"
CHECK_OUT = "2026-12-03"
OPEN = {"ok": True, "remaining": {CHECK_IN: 1, "2026-12-02": 1}}
FULL = {"ok": True, "remaining": {CHECK_IN: 0, "2026-12-02": 0}}


@contextmanager
def _running_server(data_path, log_path):
    # Port zero gives each run a separate TCP listener.
    start = (
        "import sys; from server import main; "
        "main(data_path=sys.argv[1], log_path=sys.argv[2], address=('127.0.0.1', 0))"
    )
    command = [sys.executable, "-B", "-c", start, str(data_path), str(log_path)]
    with subprocess.Popen(
        command,
        cwd=Path(__file__).resolve().parent,
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
    ) as server:
        try:
            if not select.select([server.stdout], [], [], TIMEOUT)[0]:
                raise TimeoutError("PetStay did not report a listening address.")
            greeting = server.stdout.readline().strip()
            prefix = "PetStay listening on "
            if not greeting.startswith(prefix):
                raise RuntimeError(f"Expected PetStay's listening address, got {greeting!r}.")
            address = ast.literal_eval(greeting[len(prefix):])
            yield address
            server.send_signal(signal.SIGINT)
            status = server.wait(timeout=TIMEOUT)
            if status != 0:
                raise RuntimeError(f"PetStay stopped with exit status {status}.")
        finally:
            if server.poll() is None:
                server.kill()
                server.wait(timeout=TIMEOUT)


def _exchange(conn, replies, request):
    frame = request if isinstance(request, bytes) else encode_message(request)
    conn.sendall(frame)
    line = replies.readline()
    if not line.endswith(b"\n"):
        raise ConnectionError("PetStay closed the connection before a complete reply.")
    return decode_message(line)


def _check(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label} expected {expected!r}, got {actual!r}")
    print(f"  [OK] {label}")


def main():
    query = {"op": "availability", "pet_type": "dog", "check_in": CHECK_IN,
             "check_out": CHECK_OUT}
    book = dict(query, op="book", owner_id="owner-1", pet_id="pet-1", pet_name="Milo")
    bad_request = {"ok": False, "error": "bad request"}
    save_failed = {"ok": False, "error": "save failed"}

    with TemporaryDirectory(prefix="petstay-log-demo-") as folder:
        data_path = Path(folder) / "petstay_data.json"
        log_path = Path(folder) / "petstay_operations.jsonl"
        with _running_server(data_path, log_path) as address:
            with socket.create_connection(address, timeout=TIMEOUT) as conn:
                with conn.makefile("rb") as replies:
                    _check("Malformed JSON rejected", _exchange(conn, replies, b"{\n"), bad_request)
                    _check("Same connection can query both nights", _exchange(conn, replies, query), OPEN)
                    booked = _exchange(conn, replies, book)
                    booking_id = booked.get("booking_id")
                    _check("Booking succeeds with an ID",
                           booked.get("ok") is True and isinstance(booking_id, str) and bool(booking_id),
                           True)
                    _check("Both nights are occupied", _exchange(conn, replies, query), FULL)
                    other_book = dict(book, owner_id="owner-2", pet_id="pet-2")
                    _check("Full dog area rejects another booking", _exchange(conn, replies, other_book),
                           {"ok": False, "error": f"dog area has no place left on {CHECK_IN}"})

                    cancel = {"op": "cancel", "booking_id": booking_id}
                    saved = data_path.read_bytes()
                    staged_save = Path(f"{data_path}.tmp")
                    # A directory at the temporary save path forces a real write failure.
                    staged_save.mkdir()
                    try:
                        cat_book = dict(other_book, pet_type="cat")
                        _check("Booking save failure", _exchange(conn, replies, cat_book), save_failed)
                        _check("Cancellation save failure", _exchange(conn, replies, cancel), save_failed)
                        _check("Failed saves preserve the booking file", data_path.read_bytes(), saved)
                        _check("Failed cancellation keeps both nights occupied",
                               _exchange(conn, replies, query), FULL)
                    finally:
                        staged_save.rmdir()

                    _check("Cancellation succeeds", _exchange(conn, replies, cancel), {"ok": True})
                    _check("Repeated cancellation is rejected", _exchange(conn, replies, cancel),
                           {"ok": False, "error": f"reservation {booking_id!r} has already been cancelled"})
                    _check("Cancellation frees both nights", _exchange(conn, replies, query), OPEN)

        lines = log_path.read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines]
        actual = Counter((record["op"], record["booking_id"]) for record in records)
        expected = Counter({("book", booking_id): 1, ("cancel", booking_id): 1})
        _check("Normal shutdown leaves exactly one book and one cancel event", actual, expected)
        for line in lines:
            print(f"  {line}")
    print("PASS: PetStay operation log")


if __name__ == "__main__":
    main()
