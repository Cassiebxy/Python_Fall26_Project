# M3 Concept Map — Yizhen

**Assigned concept:** Load and correctness testing  
**Files:** `load_test.py` and `client.py`

The load test starts the team's M3 TCP server and sends requests through the existing `client.exchange()` function. It verifies that concurrent operations produce the expected replies and keep saved reservations, nightly occupancy, and reported availability consistent.

| Concept | Code location | What the test verifies |
|---|---|---|
| Concurrent clients and synchronized requests | `load_test.py:56` · `client.py:41–47` | A `ThreadPoolExecutor` runs 20 clients. Each opens its own TCP connection and waits at a `Barrier` before sending its request, so the clients compete for the same reservation state. |
| Concurrent booking of the last available spot | `load_test.py:74` · `load_test.py:160–180` | Twenty different owners try to book the same two nights for their dogs. Exactly one booking succeeds, 19 are rejected because the dog area is full, and there are zero unexpected errors. The successful booking ID matches the only active reservation in the save file. |
| Concurrent cancellation of the same booking | `load_test.py:182–189` | Twenty clients try to cancel the same booking ID. One cancellation succeeds, and the other 19 report that the booking has already been cancelled. The saved status becomes `cancelled`, and both nights regain one dog spot. |
| Consistency between reservations, occupancy, and availability | `load_test.py:99–157` | The test independently counts each active reservation from check-in through the night before checkout. It compares the counts with saved occupancy, checks that occupancy stays within capacity, and verifies that the TCP availability reply equals capacity minus occupancy for both dogs and cats. |
| All-or-nothing booking across multiple nights | `load_test.py:193–211` | The test fills the second night and then requests both nights. The two-night booking is rejected, the first night remains available, and the save file stays unchanged. |
| Recovery after a server restart | `load_test.py:215–217` | The test restarts the server with the same save file and verifies that the active booking ID and both nights' availability match the state before shutdown. |
| State preservation after a save failure | `load_test.py:219–258` | A directory at the temporary save path causes booking and cancellation writes to fail. Both operations return `save failed`, the saved bytes and reported availability stay unchanged, and retrying the cancellation succeeds after the temporary path is restored. |
| Repeatability and failure reporting | `load_test.py:261–276` | Each of the three rounds uses its own temporary directory. The script prints `PASS` or `FAIL` for each round and exits with status `1` if any round fails. |

## Test Evidence

Run from the `M3` directory on macOS:

```sh
python3 -B load_test.py
```

Observed result:

```text
Summary: 3/3 rounds passed
```

In each round, concurrent booking and concurrent cancellation each produced **one success, 19 expected rejections, and zero unexpected errors**.

## Individual Contribution

I implemented the concurrency and correctness checks in `load_test.py` and updated `client.exchange()` to accept a test server address and an optional barrier while preserving its default command-line behavior. The test reuses our TCP server, request protocol, reservation state and persistence logic, and the server startup helper from `demo_operation_log.py`. OpenAI Codex assisted with drafting the test script and this documentation.
