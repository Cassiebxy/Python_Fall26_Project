# PetStay M3 · Anita

| Concept | Where | Why it is needed here |
|---|---|---|
| One lock, made once | [state.py, lines 26–29](state.py#L26-L29), loaded once at [server.py, line 67](server.py#L67) | The server builds one `ServerState`, and its `__init__` creates the only `Lock`. Every connection thread shares that object, so every thread waits on the same lock. A lock made per request or per thread would protect nothing. |
| Protected critical section: booking | [state.py, lines 41–52](state.py#L41-L52) | Copying the current state, checking capacity and overlap, reserving both nights, saving and publishing all happen inside one `with self._lock`. Two owners can never both see the last place as free, and the `with` block releases the lock even when a request is rejected. |
| Protected critical section: cancellation | [state.py, lines 54–61](state.py#L54-L61) | The "already cancelled?" check and the release of both nights happen in the same locked block, so 20 cancels of one ID release its places exactly once. |
| Protected read | [state.py, lines 36–39](state.py#L36-L39) | A query reads both nights under the same lock, so it always describes one committed state. A query can never see a booking half applied. |
| Consistent saving under the same lock | [state.py, lines 63–70](state.py#L63-L70), [services.py, lines 170–187](services.py#L170-L187) | `_commit` saves first and publishes second, and the caller already holds the lock, so `_commit` does not take it again (`Lock` is not re-entrant). M1's `save` always writes to the same `petstay_data.json.tmp` before `os.replace`, which is only safe because the lock lets one save run at a time. If the save fails, `SaveFileError` is raised before `self._service = draft`, so memory still equals the file and the client gets `save failed`. |
| Nothing slow inside the lock | [protocol.py, lines 77–92](protocol.py#L77-L92), [server.py, lines 16–24](server.py#L16-L24) | Reading the socket, parsing JSON, sending the reply and queueing the log event all happen outside `state.py`, after the lock is released. Only the save stays inside, because a booking is not confirmed until it is on disk. |
| Isolated test state | [state.py, lines 73–87](state.py#L73-L87) (`load_state(path)`) | Every test passes its own temporary path. A missing file starts the default cat=2, dog=1 areas, and a bad file is refused instead of overwritten, so tests never touch `M3/petstay_data.json`. |
| Proof with real threads | [demo_state.py, lines 56–88](demo_state.py#L56-L88) (`_race`), [lines 151–187](demo_state.py#L151-L187), [lines 203–302](demo_state.py#L203-L302) | 20 threads wait at a `Barrier` and then call the state together, for 3 rounds with a fresh folder each time. The checks compare reply IDs with the active records in the file, recount every night from the active records, restart in a new process, and cover all-or-nothing booking, concurrent readers, save failure and a bad file at startup. |

## Demo evidence

From M3, run `python3 -B demo_state.py` (about 2 seconds, exit status 0 only if every check passes).

- **Last dog place, 3 rounds:** each round gave `ok=1, AreaFullError=19`. The active IDs in the file equal the single success ID, the recount matches the saved occupancy, and a restarted process sees the same booking.
- **Same ID cancelled by 20 threads, 3 rounds:** each round gave `ok=1, ReservationAlreadyCancelledError=19`, and both nights went back to 1.
- **Readers during writes:** four reader threads query while one two-night cat stay is booked and cancelled 100 times back to back, then 5 more times with a `threading.Event` handshake. In the handshake cycles the writer waits until a reader reports the booked state before cancelling, and until a reader reports the free state before booking again. Without the handshake, nothing guarantees a reader runs between the two steps, so the old check could fail even though the state was correct. Across 10 runs every handshake was confirmed (10 of 10 each run), and no reader ever saw one night booked and the other free.
- **Save failure with 10 threads at once:** all 10 got `SaveFileError`. Memory and the file kept the old state, and the next booking finished, which shows the lock was released.
- **The checks catch a broken lock.** With the lock replaced by a no-op, every run failed: 2–3 owners booked the same last place, and 12–16 threads got `SaveFileError` because their saves collided on the shared `.tmp` file. With save and publish swapped, the save-failure check failed.
- **Through the real server:** a separate check against `server.py` with 20 TCP clients (3 rounds) gave the same counts. The file matched the reply IDs after a restart, and the operation log had exactly one `book` and one `cancel` line.

## Notes for load test

- Start an isolated server: `server.main(data_path=..., log_path=..., address=("127.0.0.1", 0))` with a fresh temporary folder, the same way `demo_operation_log.py` starts it. Read the port from the `PetStay listening on ...` line.
- Read the final state after stopping it: `load_state(path)` returns a checked state. `state.service.reservations_snapshot()` gives the records, and `state.availability(...)` gives the remaining places. Use `state.service` only after the server has stopped.
- `_saved_check` in `demo_state.py` shows how to recount each night from the active records (check-in included, check-out excluded).

## Limitations

- Each write copies the whole state inside the lock, using M1 `to_dict`/`from_dict`. That re-check is O(n²) in active bookings: about 1 ms for 100 bookings, 16 ms for 1,000 and 57 ms for 2,000. That is fine for this project, but a large system would keep a cheaper undo record instead of a full copy.
- One lock means one write at a time, even for cat and dog bookings that could not conflict. A lock per area would allow more parallel bookings, but a booking would then need to hold the right lock or locks, and saving would still need one lock because there is one file.



AI assistance: Claude helped implement the test case verifications.
