"""Anita's M3 checks: one lock keeps the shared state correct under threads.

Each round uses a new temporary folder, so M3/petstay_data.json is never touched.
The TCP load test checks the same rules through the real server.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from datetime import date

from models import (
    AreaFullError,
    InvalidSaveDataError,
    ReservationAlreadyCancelledError,
    SaveFileError,
    stay_nights,
)
from state import DATA_FILE, load_state

# Anita: lock, save and restart checks
# AI assistance: Claude assists for documentation.

HERE = os.path.dirname(os.path.abspath(__file__))
DEC_1, DEC_2, DEC_3 = "2026-12-01", "2026-12-02", "2026-12-03"
WORKERS = 20
ROUNDS = 3
TIMEOUT = 10


def _check(name, passed):
    """Print one check result"""
    print(f"  [{'OK' if passed else 'FAIL'}] {name}")
    assert passed, name


def _scenario(title, expect):
    print()
    print(f"  --- {title}")
    print(f"      expect: {expect}")


def _file_bytes(path):
    with open(path, "rb") as file:
        return file.read()


def _dogs_left(state):
    return state.availability("dog", DEC_1, DEC_3)


def _race(work, count=WORKERS):
    """Start `count` threads together and sort their results.

    Every thread waits at a Barrier, then calls work(index). Returns a Counter
    of outcomes ("ok" or the error class name; anything unplanned is "error")
    and the list of successful return values.
    """
    start = threading.Barrier(count, timeout=TIMEOUT)
    lock = threading.Lock()   # protects the two result collections below
    outcomes, values = Counter(), []

    def worker(index):
        try:
            start.wait()
            value = work(index)
            outcome = "ok"
        except (AreaFullError, ReservationAlreadyCancelledError, SaveFileError) as error:
            outcome, value = type(error).__name__, None
        except Exception:
            outcome, value = "error", None
        with lock:
            outcomes[outcome] += 1
            if outcome == "ok":
                values.append(value)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(TIMEOUT)
    if any(thread.is_alive() for thread in threads):
        outcomes["error"] += 1   # a thread stuck behind the lock
    return outcomes, values


def _counts(outcomes):
    return ", ".join(f"{name}={number}" for name, number in sorted(outcomes.items()))


def _saved_check(path):
    """Recount every night from the active records in the save file.

    Returns (active booking IDs, True if each saved occupancy equals the
    recount and stays between 0 and capacity).
    """
    with open(path, encoding="utf-8") as file:
        saved = json.load(file)
    active = [r for r in saved["reservations"] if r["status"] == "active"]
    consistent = True
    for area in saved["areas"]:
        recount = Counter()
        for record in active:
            if record["pet_type"] == area["kind"]:
                # check-in night included, check-out day excluded (M1 rule)
                for night in stay_nights(date.fromisoformat(record["check_in"]),
                                         date.fromisoformat(record["check_out"])):
                    recount[night.isoformat()] += 1
        saved_counts = {n: c for n, c in area["occupancy"].items() if c}
        if saved_counts != dict(recount):
            consistent = False
        if any(not 0 <= c <= area["capacity"] for c in area["occupancy"].values()):
            consistent = False
    return {r["booking_id"] for r in active}, consistent


def _restart_in_new_process(path):
    """A separate Python process loads the file, like a server restart."""
    code = (
        "import json, sys\n"
        "from state import load_state\n"
        "state = load_state(sys.argv[1])\n"
        f"left = state.availability('dog', '{DEC_1}', '{DEC_3}')\n"
        "active = sorted(i for i, r in state.service.reservations_snapshot().items()"
        " if r.status == 'active')\n"
        "print(json.dumps({'left': left, 'active': active}))\n"
    )
    result = subprocess.run([sys.executable, "-B", "-c", code, path], cwd=HERE,
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def _finishes(operation):
    """True if operation returns within TIMEOUT (it would hang on a stuck lock)."""
    done = threading.Event()

    def run():
        try:
            operation()
        finally:
            done.set()

    threading.Thread(target=run, daemon=True).start()
    return done.wait(TIMEOUT)


def race_round(number):
    """One full round on a fresh save file."""
    print()
    print(f"  ===== round {number} of {ROUNDS} =====")
    with tempfile.TemporaryDirectory(prefix="petstay-state-") as folder:
        path = os.path.join(folder, "petstay_data.json")
        state = load_state(path)
        cats_before = state.availability("cat", DEC_1, DEC_3)

        _scenario(f"{WORKERS} owners race for the last dog place",
                  "1 ok, 19 AreaFullError, 0 error; the file holds only the winner")
        outcomes, ids = _race(lambda i: state.book(
            f"owner-{i}", f"pet-{i}", f"Dog {i}", "dog", DEC_1, DEC_3))
        print(f"      counts: {_counts(outcomes)}")
        _check("exactly one booking succeeds and 19 are rejected for capacity",
               outcomes == Counter(ok=1, AreaFullError=WORKERS - 1))
        winner = ids[0]
        active, consistent = _saved_check(path)
        _check("saved active IDs equal the successful reply IDs", active == {winner})
        _check("saved occupancy equals a recount of active records, within capacity", consistent)
        _check("both dog nights are full and the cat area is unchanged",
               _dogs_left(state) == {DEC_1: 0, DEC_2: 0}
               and state.availability("cat", DEC_1, DEC_3) == cats_before)

        restarted = _restart_in_new_process(path)
        _check("a restarted process sees the same winner and full nights",
               restarted == {"left": {DEC_1: 0, DEC_2: 0}, "active": [winner]})

        _scenario(f"{WORKERS} clients cancel the same booking",
                  "1 ok, 19 ReservationAlreadyCancelledError; both nights free again")
        outcomes, _ = _race(lambda i: state.cancel(winner))
        print(f"      counts: {_counts(outcomes)}")
        _check("exactly one cancellation succeeds",
               outcomes == Counter(ok=1, ReservationAlreadyCancelledError=WORKERS - 1))
        active, consistent = _saved_check(path)
        _check("no active booking is left in the file, counts still match", active == set() and consistent)
        _check("both nights have one place again", _dogs_left(state) == {DEC_1: 1, DEC_2: 1})


def main():
    print("== Anita: one lock for the shared server state ==")
    real_file_before = _file_bytes(DATA_FILE) if os.path.exists(DATA_FILE) else None

    for number in range(1, ROUNDS + 1):
        race_round(number)

    print()
    print("  ===== single-run checks =====")
    with tempfile.TemporaryDirectory(prefix="petstay-state-") as folder:
        path = os.path.join(folder, "petstay_data.json")
        state = load_state(path)

        _scenario("All nights or none", "a two-night request fails if one night is full; the free night stays free")
        state.book("o-rex", "p-rex", "Rex", "dog", DEC_2, DEC_3)
        before = _file_bytes(path)
        outcomes, _ = _race(lambda i: state.book(
            f"owner-{i}", f"pet-{i}", f"Dog {i}", "dog", DEC_1, DEC_3))
        print(f"      counts: {_counts(outcomes)}")
        _check("every two-night request is rejected", outcomes == Counter(AreaFullError=WORKERS))
        _check("first night still has its place", _dogs_left(state) == {DEC_1: 1, DEC_2: 0})
        _check("the save file did not change", _file_bytes(path) == before)

        _scenario("Readers during writes",
                  "a two-night cat stay is booked and cancelled 100 times freely, then 5 times with "
                  "reader handshakes; every query shows both nights equal")
        stop = threading.Event()
        booked_seen = threading.Event()   # set by a reader that saw both nights booked
        free_seen = threading.Event()     # set by a reader that saw both nights free
        seen, mixed = Counter(), []
        seen_lock = threading.Lock()   # protects seen and mixed (demo bookkeeping only)

        def reader():
            while not stop.is_set():
                result = tuple(state.availability("cat", DEC_1, DEC_3).values())
                with seen_lock:
                    seen[result] += 1
                    if result[0] != result[1]:
                        mixed.append(result)
                if result == (1, 1):
                    booked_seen.set()
                elif result == (2, 2):
                    free_seen.set()

        readers = [threading.Thread(target=reader) for _ in range(4)]
        for thread in readers:
            thread.start()

        # 1) Free-running: the writer books and cancels back to back. Readers may
        #    or may not run between the two steps, so only consistency is checked.
        for i in range(100):
            booking_id = state.book("o-cat", "p-cat", "Mimi", "cat", DEC_1, DEC_3)
            state.cancel(booking_id)

        # 2) Handshake: after each step the writer waits until a reader reports
        #    that state, so both committed states are seen whatever the scheduling.
        confirmed = []
        for i in range(5):
            booked_seen.clear()
            booking_id = state.book("o-cat", "p-cat", "Mimi", "cat", DEC_1, DEC_3)
            confirmed.append(booked_seen.wait(TIMEOUT))
            free_seen.clear()
            state.cancel(booking_id)
            confirmed.append(free_seen.wait(TIMEOUT))

        stop.set()
        for thread in readers:
            thread.join(TIMEOUT)
        print(f"      reads: {sum(seen.values())}, handshakes confirmed: {sum(confirmed)} of {len(confirmed)}")
        _check("no reader saw one night booked and the other not", not mixed)
        _check("a reader confirmed the booked state and the free state in all 5 handshake cycles",
               all(confirmed))
        _check("readers saw only the free and the booked state", set(seen) == {(2, 2), (1, 1)})

        _scenario("Save failure under contention",
                  "every write reports SaveFileError; memory and file keep the old state")
        before_file, before_state = _file_bytes(path), state.service.to_dict()
        blocker = path + ".tmp"   # M1 save writes here first; a folder makes it fail
        os.mkdir(blocker)
        try:
            outcomes, _ = _race(lambda i: state.book(
                f"owner-{i}", f"pet-{i}", f"Cat {i}", "cat", DEC_1, DEC_3), count=10)
            print(f"      counts: {_counts(outcomes)}")
            _check("all ten bookings report SaveFileError", outcomes == Counter(SaveFileError=10))
            _check("memory still holds the last committed state",
                   state.service.to_dict() == before_state)
            _check("the old save file is unchanged and still loads",
                   _file_bytes(path) == before_file
                   and load_state(path).service.to_dict() == before_state)
        finally:
            os.rmdir(blocker)
        _check("the lock was released: a new booking finishes and is saved",
               _finishes(lambda: state.book("o-luna", "p-luna", "Luna", "cat", DEC_1, DEC_3))
               and load_state(path).availability("cat", DEC_1, DEC_3) == {DEC_1: 1, DEC_2: 1})

        _scenario("Bad save file at startup", "the server refuses to start and leaves the file as it was")
        with open(path, encoding="utf-8") as file:
            bad = json.load(file)
        bad["areas"][1]["occupancy"][DEC_1] = 1   # Rex only covers Dec 2
        with open(path, "w", encoding="utf-8") as file:
            json.dump(bad, file)
        bad_bytes = _file_bytes(path)
        try:
            load_state(path)
            message = None
        except InvalidSaveDataError as error:
            message = str(error)
        _check("inconsistent file is rejected", message is not None)
        print(f"         reason: {message}")
        _check("rejected file is left untouched", _file_bytes(path) == bad_bytes)

    real_file_after = _file_bytes(DATA_FILE) if os.path.exists(DATA_FILE) else None
    _check("the real M3/petstay_data.json was never touched", real_file_after == real_file_before)
    print()
    print("PASS: Anita state checks")


if __name__ == "__main__":
    main()
