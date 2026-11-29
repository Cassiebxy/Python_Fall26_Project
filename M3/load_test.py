"""Test concurrent booking and cancellation against the real M3 server."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time


CLIENT_COUNT = 20
CHECK_IN = "2026-12-01"
CHECK_OUT = "2026-12-03"
NIGHTS = ("2026-12-01", "2026-12-02")
HOST = "127.0.0.1"
TIMEOUT = 10
M3_DIR = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def exchange(address, request, start_barrier=None):
    """Send one JSON Lines request and decode the server's reply."""
    with socket.create_connection(address, timeout=TIMEOUT) as connection:
        if start_barrier is not None:
            start_barrier.wait(timeout=TIMEOUT)

        message = json.dumps(request).encode("utf-8") + b"\n"
        connection.sendall(message)

        with connection.makefile("rb") as reader:
            line = reader.readline()

    if not line:
        raise ConnectionError("Server closed the connection without a reply")

    reply = json.loads(line)
    if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
        raise ValueError(f"Invalid server reply: {reply!r}")
    return reply


def availability(address, pet_type):
    reply = exchange(
        address,
        {
            "op": "availability",
            "pet_type": pet_type,
            "check_in": CHECK_IN,
            "check_out": CHECK_OUT,
        },
    )
    require(reply["ok"], f"Availability query failed: {reply}")
    return reply["remaining"]


@contextmanager
def running_server(data_path, log_path):
    """Launch the existing server with isolated test files."""
    with socket.socket() as port_socket:
        port_socket.bind((HOST, 0))
        port = port_socket.getsockname()[1]

    address = (HOST, port)
    startup_code = (
        "import sys; import server; "
        "server.main(data_path=sys.argv[1], log_path=sys.argv[2], "
        "address=('127.0.0.1', int(sys.argv[3])))"
    )

    with (data_path.parent / "server-output.txt").open("w+") as output:
        process = subprocess.Popen(
            [
                sys.executable,
                "-u",
                "-c",
                startup_code,
                str(data_path),
                str(log_path),
                str(port),
            ],
            cwd=str(M3_DIR),
            stdout=output,
            stderr=subprocess.STDOUT,
        )

        try:
            deadline = time.monotonic() + TIMEOUT
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    availability(address, "dog")
                except ConnectionRefusedError:
                    time.sleep(0.05)
                else:
                    break
            else:
                output.seek(0)
                raise RuntimeError(f"Server did not start:\n{output.read()}")

            yield address
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=TIMEOUT)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def book_request(client_number):
    return {
        "op": "book",
        "owner_id": f"owner-{client_number}",
        "pet_id": f"dog-{client_number}",
        "pet_name": f"Dog {client_number}",
        "pet_type": "dog",
        "check_in": CHECK_IN,
        "check_out": CHECK_OUT,
    }


def run_concurrently(address, requests):
    barrier = threading.Barrier(len(requests))

    def send(request):
        try:
            return exchange(address, request, barrier)
        except (OSError, ValueError, threading.BrokenBarrierError) as error:
            return {"ok": False, "client_error": repr(error)}

    with ThreadPoolExecutor(max_workers=len(requests)) as executor:
        return list(executor.map(send, requests))


def check_replies(label, replies, expected_rejection):
    counts = Counter()
    successful = []
    unexpected = []

    for reply in replies:
        if reply["ok"]:
            counts["success"] += 1
            successful.append(reply)
            continue

        message = str(reply.get("error", "")).lower()
        if "client_error" not in reply and expected_rejection in message:
            counts["expected_rejection"] += 1
        else:
            counts["unexpected_error"] += 1
            unexpected.append(reply)

    print(
        f"  {label}: success={counts['success']}, "
        f"expected rejection={counts['expected_rejection']}, "
        f"unexpected error={counts['unexpected_error']}"
    )
    require(
        counts["success"] == 1
        and counts["expected_rejection"] == CLIENT_COUNT - 1
        and counts["unexpected_error"] == 0,
        f"{label}: unexpected results. Error replies: {unexpected}",
    )
    return successful[0]


def saved_reservations(data_path):
    with data_path.open(encoding="utf-8") as source:
        saved = json.load(source)

    reservations = saved["reservations"]
    if isinstance(reservations, dict):
        return reservations
    return {record["booking_id"]: record for record in reservations}


def check_availability(address, dog_spaces):
    dog = availability(address, "dog")
    cat = availability(address, "cat")
    require(
        dog == dict.fromkeys(NIGHTS, dog_spaces),
        f"Wrong dog availability: {dog}",
    )
    require(cat == dict.fromkeys(NIGHTS, 2), f"Wrong cat availability: {cat}")
    print(f"  Availability: dog={dog}, cat={cat}")


def run_round():
    with tempfile.TemporaryDirectory(prefix="petstay-load-") as directory:
        test_dir = Path(directory)
        data_path = test_dir / "reservations.json"
        log_path = test_dir / "operations.jsonl"

        with running_server(data_path, log_path) as address:
            check_availability(address, dog_spaces=1)

            requests = [book_request(number) for number in range(CLIENT_COUNT)]
            reply = check_replies(
                "Concurrent booking",
                run_concurrently(address, requests),
                expected_rejection="full",
            )
            booking_id = reply["booking_id"]

            records = saved_reservations(data_path)
            active_ids = {
                record_id
                for record_id, record in records.items()
                if record["status"] == "active"
            }
            require(
                active_ids == {booking_id},
                f"Successful ID {booking_id} does not match saved IDs {active_ids}",
            )
            print(f"  Saved active booking matches TCP reply: {booking_id}")
            check_availability(address, dog_spaces=0)

            requests = [
                {"op": "cancel", "booking_id": booking_id}
                for _ in range(CLIENT_COUNT)
            ]
            check_replies(
                "Concurrent cancellation",
                run_concurrently(address, requests),
                expected_rejection="already cancelled",
            )

            records = saved_reservations(data_path)
            require(
                records[booking_id]["status"] == "cancelled",
                f"Booking {booking_id} was not saved as cancelled",
            )
            require(
                all(record["status"] != "active" for record in records.values()),
                "An active reservation remained after cancellation",
            )
            check_availability(address, dog_spaces=1)


def main():
    for round_number in range(1, 4):
        print(f"Round {round_number}/3")
        try:
            run_round()
        except (AssertionError, KeyError, OSError, RuntimeError, ValueError) as error:
            print(f"  FAIL: {error}", file=sys.stderr)
            return 1
        print("  PASS\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
