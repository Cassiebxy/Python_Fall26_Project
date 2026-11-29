# PetStay M3 · Kyrie

| Concept | Where | Why it is needed here |
|---|---|---|
| Protected availability read | [protocol.py, lines 76–77](protocol.py#L76-L77), [state.py, lines 26–39](state.py#L26-L39) | The request handler uses `ServerState.availability()`. One lock covers the whole read and the complete booking and cancellation transactions. |
| Producers publish committed events | [protocol.py, lines 76–93](protocol.py#L76-L93), [state.py, lines 41–70](state.py#L41-L70) | A worker submits the immutable booking or cancellation event only after the state method has saved, published, and released the lock. Queries, rejected requests, and failed saves produce zero events. |
| Consumer writes in the background | [operation_log.py, lines 15–23](operation_log.py#L15-L23), [lines 31–39](operation_log.py#L31-L39), [server.py, lines 66–71](server.py#L66-L71) | Connection threads share a queue, and one worker appends each event to a separate JSON Lines file. Staff can review completed operations while the server continues processing reservations. |
| Stop and drain after producers exit | [server.py, lines 53–74](server.py#L53-L74), [operation_log.py, lines 39–42](operation_log.py#L39-L42) | The server waits for connection workers before sending the stop marker. The queue delivers earlier events before the marker, and the server joins the writer before exit. |
| End-to-end evidence | [demo_operation_log.py, lines 74–126](demo_operation_log.py#L74-L126) | The demo drives a fresh TCP instance and checks the actual log after normal shutdown. It verifies both successful events and several paths that must produce zero events. |

## Demo evidence

From M3, run `python3 -B demo_operation_log.py` on macOS or Linux. The run verified that the existing connection could query after malformed input, that failed saves preserved the prior booking file, and that cancellation restored availability on both nights. The log contained exactly one `book` and one `cancel` with the same booking ID. The booking ID changes each run.

Three integration rounds with 20 simultaneous TCP clients each returned one successful booking, 19 capacity rejections, and zero unexpected errors. After restart, the same ID was active and both nights had zero remaining places. The cancellation rounds returned one success, 19 repeat-cancellation rejections, and zero unexpected errors. Each run finished with two log lines.

## Integration

- The state methods are `availability(pet_type, check_in, check_out)`, `book(...)` with a booking ID result, and `cancel(booking_id)`. Booking and cancellation finish saving and publish the new state before returning.
- The server supplies `record_event` to `process_line`. The callback accepts one `(op, booking_id)` tuple.
- Tests can pass temporary `data_path` and `log_path` values to `server.main`. Parse the log as JSON Lines and compare counts for each `(op, booking_id)` pair. Concurrent enqueue order may differ from the commit order.

## Presentation notes

**Slide** · Put this flow above the two lines from the live demo.

```text
Connection worker → successful save and publish → Queue → one log writer
Stop accepting → join connection workers → put STOP → join log writer
```

**Speaker notes (about 90 seconds)**

When the server successfully books or cancels a stay, staff need a record of the operation and its booking ID. Each connection thread acts as a producer. It waits for the state method to finish saving and publishing the update. By the time it puts the event on the shared queue, the reservation lock has been released. A single background thread consumes the events and appends them to the operations file. That design keeps the log disk writes outside the reservation lock.

In this run, we booked one stay, cancelled it, and sent several requests that were rejected. The log has two entries with the same ID, one for the booking and one for the cancellation. During shutdown, the server joins the connection threads first, then sends the stop marker and joins the log writer. Every previously queued event gets its turn before that marker. If the process ends abruptly, queued log entries may be lost. The reservation JSON remains the source for recovery.

Class references include Lecture 9 pp. 31–32 for the queue and stop marker, and Lab 5B cell 9 for the shared lock and save. OpenAI Codex assisted with implementation, verification, and documentation.
