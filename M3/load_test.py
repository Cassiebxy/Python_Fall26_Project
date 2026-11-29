"""Run PetStay's M3 concurrency and correctness checks."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, BrokenBarrierError

from client import exchange
from demo_operation_log import _running_server


CLIENT_COUNT = 20
ROUNDS = 3
CHECK_IN = "2026-12-01"
SECOND_NIGHT = "2026-12-02"
CHECK_OUT = "2026-12-03"
NIGHTS = (CHECK_IN, SECOND_NIGHT)
CAPACITIES = {"cat": 2, "dog": 1}


def check(label, actual, expected):
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def availability(address, pet_type):
    reply = exchange(
        {
            "op": "availability",
            "pet_type": pet_type,
            "check_in": CHECK_IN,
            "check_out": CHECK_OUT,
        },
        address=address,
    )
    check(f"{pet_type} availability reply", reply["ok"], True)
    return reply["remaining"]


def book_request(pet_id, check_in=CHECK_IN, pet_type="dog"):
    return {
        "op": "book",
        "owner_id": f"owner-{pet_id}",
        "pet_id": pet_id,
        "pet_name": f"Pet {pet_id}",
        "pet_type": pet_type,
        "check_in": check_in,
        "check_out": CHECK_OUT,
    }


def concurrent_requests(address, requests):
    start_barrier = Barrier(len(requests))

    def send(request):
        try:
            return exchange(
                request,
                address=address,
                start_barrier=start_barrier,
            )
        except (OSError, ValueError, BrokenBarrierError) as error:
            start_barrier.abort()
            return {"ok": False, "client_error": repr(error)}

    with ThreadPoolExecutor(max_workers=len(requests)) as workers:
        return list(workers.map(send, requests))


def check_race(label, replies, rejection_message):
    expected_rejection = {"ok": False, "error": rejection_message}
    successes = [reply for reply in replies if reply["ok"]]
    rejected = [reply for reply in replies if reply == expected_rejection]
    unexpected = [
        reply for reply in replies
        if not reply["ok"] and reply != expected_rejection
    ]

    print(
        f"  {label}: success={len(successes)}, "
        f"expected rejection={len(rejected)}, "
        f"unexpected error={len(unexpected)}"
    )
    if unexpected:
        print(f"    Unexpected replies: {unexpected}")

    check(
        f"{label} counts",
        (len(successes), len(rejected), len(unexpected)),
        (1, CLIENT_COUNT - 1, 0),
    )
    return successes[0]


def check_state(address, data_path, expected_active_ids, expected_dog_spaces):
    """Compare saved reservations, saved occupancy, and TCP availability."""
    saved = json.loads(data_path.read_text(encoding="utf-8"))
    records = saved["reservations"]
    by_id = {record["booking_id"]: record for record in records}
    check("Unique saved booking IDs", len(by_id), len(records))

    active = [record for record in records if record["status"] == "active"]
    check(
        "Active booking IDs in save",
        {record["booking_id"] for record in active},
        expected_active_ids,
    )

    # Count each active reservation from check-in through the night
    # before check-out, independently of the saved occupancy table.
    occupied = Counter()
    for record in active:
        night = date.fromisoformat(record["check_in"])
        check_out = date.fromisoformat(record["check_out"])
        while night < check_out:
            occupied[record["pet_type"], night.isoformat()] += 1
            night += timedelta(days=1)

    areas = saved["areas"]
    check("Saved area types", Counter(area["kind"] for area in areas),
          Counter({"cat": 1, "dog": 1}))

    for area in areas:
        pet_type = area["kind"]
        capacity = area["capacity"]
        check(f"{pet_type} capacity", capacity, CAPACITIES[pet_type])
        occupancy = area["occupancy"]

        # Include every night in the save and every night in an active stay.
        saved_and_active_nights = set(occupancy) | {
            night for kind, night in occupied if kind == pet_type
        }
        for night in sorted(saved_and_active_nights):
            actual = occupancy.get(night, 0)
            check(f"{pet_type} {night} occupancy in range",
                  0 <= actual <= capacity, True)
            check(f"{pet_type} {night} occupancy",
                  actual, occupied[pet_type, night])

        remaining = availability(address, pet_type)
        check(
            f"{pet_type} TCP availability matches saved occupancy",
            remaining,
            {night: capacity - occupancy.get(night, 0) for night in NIGHTS},
        )
        expected = (
            expected_dog_spaces if pet_type == "dog"
            else dict.fromkeys(NIGHTS, CAPACITIES["cat"])
        )
        check(f"{pet_type} nightly availability", remaining, expected)
        print(f"    {pet_type}: remaining={remaining}")

    return by_id


def run_round(folder):
    data_path = folder / "petstay_data.json"
    log_path = folder / "petstay_operations.jsonl"
    dog_open = dict.fromkeys(NIGHTS, 1)
    dog_full = dict.fromkeys(NIGHTS, 0)
    second_night_full = {CHECK_IN: 1, SECOND_NIGHT: 0}

    with _running_server(data_path, log_path) as address:
        # This check includes a real TCP query before the race starts.
        print("  Fresh server")
        check_state(address, data_path, set(), dog_open)

        requests = [book_request(f"race-{i}") for i in range(CLIENT_COUNT)]
        winner = check_race(
            "Concurrent booking",
            concurrent_requests(address, requests),
            f"dog area has no place left on {CHECK_IN}",
        )
        winner_id = winner["booking_id"]
        check_state(address, data_path, {winner_id}, dog_full)
        print(f"    Successful booking ID matches the save: {winner_id}")

        cancel = {"op": "cancel", "booking_id": winner_id}
        check_race(
            "Concurrent cancellation",
            concurrent_requests(address, [cancel] * CLIENT_COUNT),
            f"reservation {winner_id!r} has already been cancelled",
        )
        saved = check_state(address, data_path, set(), dog_open)
        check("Winning reservation status", saved[winner_id]["status"], "cancelled")

        # Book only the second night. A request for both nights must
        # fail without taking the first night's remaining place.
        print("  Multi-night all-or-nothing booking")
        blocker = exchange(
            book_request("second-night", check_in=SECOND_NIGHT),
            address=address,
        )
        check("Second-night booking succeeds", blocker["ok"], True)
        blocker_id = blocker["booking_id"]
        check_state(address, data_path, {blocker_id}, second_night_full)

        before_rejection = data_path.read_bytes()
        rejected = exchange(book_request("both-nights"), address=address)
        check(
            "Two-night booking rejected on the second night",
            rejected,
            {"ok": False, "error": f"dog area has no place left on {SECOND_NIGHT}"},
        )
        check("Rejected booking leaves the save unchanged",
              data_path.read_bytes(), before_rejection)
        check_state(address, data_path, {blocker_id}, second_night_full)

    # The existing server helper stops the first process. The next
    # process starts on a new port and loads the same reservation file.
    print("  Restart with the same save")
    with _running_server(data_path, log_path) as address:
        check_state(address, data_path, {blocker_id}, second_night_full)

        print("  Save failure and rollback")
        before_failure = data_path.read_bytes()
        staged_save = data_path.with_name(data_path.name + ".tmp")

        # Reuse the failure setup from demo_operation_log.py. A directory
        # here makes the real save fail when it tries to open its temp file.
        staged_save.mkdir()
        try:
            failed_cancel = exchange(
                {"op": "cancel", "booking_id": blocker_id},
                address=address,
            )
            check("Cancellation reports save failure",
                  failed_cancel, {"ok": False, "error": "save failed"})
            check("Failed cancellation preserves the save",
                  data_path.read_bytes(), before_failure)
            check_state(address, data_path, {blocker_id}, second_night_full)

            failed_book = exchange(
                book_request("failed-cat-booking", pet_type="cat"),
                address=address,
            )
            check("Booking reports save failure",
                  failed_book, {"ok": False, "error": "save failed"})
            check("Failed booking preserves the save",
                  data_path.read_bytes(), before_failure)
            check_state(address, data_path, {blocker_id}, second_night_full)
        finally:
            staged_save.rmdir()

        # Retrying the same cancellation also proves the server kept
        # the reservation active in memory after the failed save.
        retry = exchange(
            {"op": "cancel", "booking_id": blocker_id},
            address=address,
        )
        check("Cancellation succeeds after the save path is restored",
              retry, {"ok": True})
        saved = check_state(address, data_path, set(), dog_open)
        check("Retried reservation status", saved[blocker_id]["status"], "cancelled")


def main():
    failures = 0
    for number in range(1, ROUNDS + 1):
        print(f"Round {number}/{ROUNDS}", flush=True)
        try:
            with TemporaryDirectory(prefix="petstay-load-") as folder:
                run_round(Path(folder))
        except (AssertionError, KeyError, OSError, RuntimeError,
                ValueError, TypeError) as error:
            failures += 1
            print(f"  FAIL: {error}", flush=True)
        else:
            print("  PASS", flush=True)

    print(f"Summary: {ROUNDS - failures}/{ROUNDS} rounds passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
