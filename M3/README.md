# PetStay M3

PetStay serves concurrent TCP clients that check nightly availability, book a stay, and cancel a reservation.

## Run the server and client

Use Python 3.7 or later. Run the server and client from M3 in separate terminals.

```bash
python3 server.py
```

```bash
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

After a booking or cancellation is saved and published, its connection worker puts an immutable `(op, booking_id)` tuple on a shared `queue.Queue`. One background worker appends those events to `petstay_operations.jsonl` in M3, so log writes run outside the reservation lock. A line has the fields `op` and `booking_id`, for example `{"op":"book","booking_id":"<id>"}`. Only successful `book` and `cancel` operations produce events.

For an isolated instance, call `server.main(data_path=..., log_path=..., address=("127.0.0.1", 0))` with separate paths in an existing temporary directory. The server prints its assigned address. Compare the counts of each `(op, booking_id)` pair, since concurrent commits can enqueue in a different order.

The log lets staff review completed operations. Recovery reads `petstay_data.json`. An abrupt process exit can lose queued log entries. If a log write fails, the writer reports the error on stderr and drains the queue without writing more entries for that run.

## Operation log demo

From M3 on macOS or Linux, run `python3 -B demo_operation_log.py`. The demo starts a real server on a temporary port with a fresh save and log. It exercises a booking, a cancellation, invalid input, full capacity, repeat cancellation, and failed saves. After it stops the server normally, it checks that the same booking ID appears in exactly two lines, one for `book` and one for `cancel`, and prints PASS.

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

[Xinyi’s demo instructions and class references](Concept_Map_Xinyi.md)

[Kyrie’s demo evidence and presentation notes](Concept_Map_Kyrie.md)

## Team contributions

| Contributor | Contribution |
|---|---|
| Xinyi | Threaded TCP server, connection shutdown, and connection concurrency demo. |
| Kyrie | Locked query dispatch, committed operation events, queue consumer and server wiring, log demo, and concept map. OpenAI Codex assisted with implementation, verification, and documentation. |
