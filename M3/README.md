# PetStay M3
**Final Presentation:** [PetStay Google Slides](https://docs.google.com/presentation/d/1Xx8vMqdbYyjslTc0FChqvclsPLYlguYqj9roFDRUMzI/edit?usp=sharing)

PetStay serves concurrent TCP clients that check nightly availability, book a stay, and cancel a reservation.

## Run the server and client

Use Python 3.7 or later. Run the server and client from M3 in separate terminals.

```sh
python3 server.py
```

```sh
python3 client.py availability dog 2026-12-01 2026-12-03
python3 client.py book o1 p1 Milo dog 2026-12-01 2026-12-03
python3 client.py cancel YOUR_BOOKING_ID
```

Replace `YOUR_BOOKING_ID` with the ID returned by the booking. The server listens on `127.0.0.1:5050` and saves reservations to `petstay_data.json` in M3. A fresh save has two cat places and one dog place per night. Press Ctrl+C to stop the server and finish writing queued log entries.

## Network protocol

Each request and reply is a UTF-8 JSON object followed by a newline. Required request fields are strings. Dates use `YYYY-MM-DD`. A stay includes the check-in night and excludes the check-out date.

| Operation | Request | Successful reply |
|---|---|---|
| `availability` | `{"op":"availability","pet_type":"dog","check_in":"2026-12-01","check_out":"2026-12-03"}` | `{"ok":true,"remaining":{"2026-12-01":1,"2026-12-02":1}}` |
| `book` | `{"op":"book","owner_id":"o1","pet_id":"p1","pet_name":"Milo","pet_type":"dog","check_in":"2026-12-01","check_out":"2026-12-03"}` | `{"ok":true,"booking_id":"<id>"}` |
| `cancel` | `{"op":"cancel","booking_id":"<id>"}` | `{"ok":true}` |

Errors use the shape `{"ok":false,"error":"bad request"}`. Malformed JSON, invalid UTF-8, or missing or incorrectly typed fields return `bad request`. An unsupported operation name returns `unknown op`. Business errors describe the reason for rejection, such as a full night or an already cancelled reservation. A failed booking or cancellation save returns `save failed`.

## Operation log

After a booking or cancellation is saved and published, its connection worker puts an immutable `(op, booking_id)` tuple on a shared `queue.Queue`. One background worker appends those events to `petstay_operations.jsonl` in M3, so log writes run outside the reservation lock. A line has the fields `op` and `booking_id`, for example `{"op":"book","booking_id":"<id>"}`. Only successful `book` and `cancel` operations produce events. For an isolated instance, call `server.main(data_path=..., log_path=..., address=("127.0.0.1", 0))` with separate paths in an existing temporary directory. The server prints its assigned address. Compare the counts of each `(op, booking_id)` pair, since concurrent commits can enqueue in a different order. The log lets staff review completed operations. Recovery reads `petstay_data.json`. An abrupt process exit can lose queued log entries. If a log write fails, the writer reports the error on stderr and drains the queue without writing more entries for that run.

## Operation log demo

From M3 on macOS or Linux, run `python3 -B demo_operation_log.py`. The demo starts a real server on a temporary port with a fresh save and log. It exercises a booking, a cancellation, invalid input, full capacity, repeat cancellation, and failed saves. After it stops the server normally, it checks that the same booking ID appears in exactly two lines, one for `book` and one for `cancel`, and prints PASS.

## Connection concurrency demo

From M3, start the echo server in one terminal.

```sh
python3 demo_server.py echo-server
```

In a second terminal, run the concurrent connection check.

```sh
python3 demo_server.py concurrent
```

The demo expects four `OK` checks. Client A holds an unfinished request open while client B receives its own reply. Client A then completes its request and receives a reply on its original connection. Press Ctrl+C in the echo-server terminal when finished.

## Shared state and persistence demo

From M3, run:

```sh
python3 -B demo_state.py
```

This demo exercises the shared `ServerState` with real threads and isolated save files. It checks concurrent bookings and cancellations, readers during writes, all-or-nothing booking, restart recovery, save failures, and rejection of invalid save data. It exits with status `0` only if every check passes.

## TCP load and correctness test

From M3 on macOS or Linux, run:

```sh
python3 -B load_test.py
```

The script starts its own M3 server on a temporary port. Each of its three rounds uses a fresh temporary directory for the save and operation log. The test uses the existing `client.exchange()` function with a test address and a barrier that holds each client until all 20 are ready to send.

| Scenario | What the test checks |
|---|---|
| Twenty clients book the last dog place for December 1 and 2 | One booking succeeds, 19 are rejected for capacity, and zero unexpected errors occur. The successful reply ID matches the only active saved reservation. Dog availability is zero on both nights. |
| Twenty clients cancel the same booking | One cancellation succeeds, 19 are rejected as already cancelled, and zero unexpected errors occur. The saved record becomes `cancelled`, and one dog place opens on both nights. |
| Nightly occupancy and availability | The test recounts occupancy from active reservations using check-in inclusive and checkout exclusive dates. The counts match saved occupancy, stay within capacity, and agree with the availability returned over TCP. Cat availability remains two places per night. |
| A two-night request encounters a full second night | The request is rejected, the first night remains available, and the save stays unchanged. |
| Server restart | The new server loads the same save file and reports the same active booking ID and nightly availability. |
| Booking and cancellation save failures | Both operations return `save failed`. The save file and reported availability stay unchanged. Retrying the cancellation succeeds after the temporary save path is restored. |

The observed local run on macOS reported:

```text
Summary: 3/3 rounds passed
```

In each round, both concurrent checks produced one success, 19 expected rejections, and zero unexpected errors. The script exits with status `1` if any round fails.

## Interactive load test demo

From the repository root, run:

```sh
python3 M3/demo_window.py
```

The script opens a local browser window. Click **Run load test** to run the existing TCP load test. The page shows both nights' availability, booking and cancellation counts, and the original test output. Click **Next** to advance through booking, cancellation, the two-night conflict, and the summary. If the browser does not open automatically, use the local URL printed in the terminal. Press Ctrl+C in that terminal to stop the demo.

## Concept map

| Concept | Where | Why it is needed here |
|---|---|---|
| Concurrent server — one thread per connection | [server.py, lines 27–52](server.py#L27-L52) | The listener starts a worker for each accepted socket and immediately returns to accept. A client waiting for a newline can stay connected while another client gets a reply. |
| Shared server state and socket I/O outside the critical section | [server.py, lines 16–24](server.py#L16-L24), [lines 66–71](server.py#L66-L71) | All workers receive the same state loaded at startup. Reading a line and sending its reply happen on the connection worker, outside the booking operation. Protection of the booking update belongs in the shared state module. |
| Worker shutdown and join | [server.py, lines 53–63](server.py#L53-L63) | Closing the listener stops new connections. Shutting down socket reads wakes workers waiting for a newline so the server can join them. |
| Protected availability read | [protocol.py, lines 76–77](protocol.py#L76-L77), [state.py, lines 26–39](state.py#L26-L39) | The protocol calls the public state method. That method reads every requested night under the same lock used by writers, so the result describes one committed state. |
| Protected booking | [state.py, lines 41–52](state.py#L41-L52) | Copying the state, checking capacity, reserving all nights, and committing happen under one lock. At most one client can book the final place. |
| Protected cancellation | [state.py, lines 54–61](state.py#L54-L61) | The status check, release of space, and commit happen under one lock. Concurrent cancellations of a single ID release its places only once. |
| Consistent saving | [state.py, lines 63–70](state.py#L63-L70), [services.py, lines 170–187](services.py#L170-L187) | The writer saves the draft under the transaction lock and publishes it after the temporary file has replaced the old save. A save error leaves the previous committed state available. |
| Producer and consumer | [protocol.py, lines 76–93](protocol.py#L76-L93), [operation_log.py, lines 15–23](operation_log.py#L15-L23), [lines 31–39](operation_log.py#L31-L39) | Producers submit only committed events. A single consumer writes the file, so booking and cancellation workers can carry on while it writes. |
| Queue shutdown | [server.py, lines 53–74](server.py#L53-L74), [operation_log.py, lines 39–42](operation_log.py#L39-L42) | Once the connection workers have joined, the server sends one stop marker and waits for the writer to finish earlier events. |
| Concurrent load and reply checks | [client.py, lines 41–47](client.py#L41-L47), [load_test.py, lines 56–96](load_test.py#L56-L96), [lines 160–189](load_test.py#L160-L189) | Twenty independent TCP clients synchronize before sending. The test distinguishes successful replies, expected business rejections, and unexpected errors for both booking and cancellation. |
| Saved-state and availability checks | [load_test.py, lines 99–157](load_test.py#L99-L157), [lines 193–258](load_test.py#L193-L258) | The script compares reply IDs with saved reservations, recounts nightly occupancy, and checks availability after rejected bookings, restarts, and failed saves. |
| Repeatable correctness checks | [load_test.py, lines 261–276](load_test.py#L261-L276) | Each round starts with a fresh temporary directory. The script prints a result for every round and reports failure through its exit status if any round fails. |

- [Xinyi’s demo instructions and class references](Concept_Map_Xinyi.md)
- [Anita’s shared-state, locking, and persistence checks](Concept_Map_Anita.md)
- [Kyrie’s demo evidence and presentation notes](Concept_Map_Kyrie.md)
- [Yizhen’s load test, correctness checks, and test evidence](Concept_Map_Yizhen.md)

## Team contributions

| Contributor | Contribution |
|---|---|
| Xinyi | Threaded TCP server, connection shutdown, and connection concurrency demo. |
| Anita | Shared `ServerState`, single-lock booking and cancellation transactions, protected availability reads, and consistent saving. Added the state demo covering concurrency, restart recovery, and save failures. |
| Kyrie | Locked query dispatch, committed operation events, queue consumer and server wiring, log demo, and concept map. OpenAI Codex assisted with implementation, verification, and documentation. |
| Yizhen | End-to-end TCP load and correctness testing, the optional test address and barrier in `client.exchange()`, and integration of the team README. OpenAI Codex assisted with drafting the load test and documentation. |
