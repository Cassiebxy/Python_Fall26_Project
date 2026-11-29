# PetStay M3 · Xinyi Bao

| Concept | Where | Why it is needed here |
|---|---|---|
| Concurrent server — one thread per connection | [server.py, lines 22–47](server.py#L22-L47) | The listener starts a worker for each accepted socket and immediately returns to accept. A client waiting for a newline can stay connected while another client gets a reply. |
| Shared server state and socket I/O outside the critical section | [server.py, lines 11–19](server.py#L11-L19), [lines 61–66](server.py#L61-L66) | All workers receive the same state loaded at startup. Reading a line and sending its reply happen on the connection worker, outside the booking operation. Protection of the booking update belongs in the shared state module. |
| Worker shutdown and join | [server.py, lines 48–58](server.py#L48-L58) | Closing the listener stops new connections. Shutting down socket reads wakes workers waiting for a newline so the server can join them. |

## Demo evidence

[demo_server.py, lines 57–69](demo_server.py#L57-L69) first confirms that A is being served. B then receives its own reply while A has an unfinished request. A completes its request and receives its reply on its original connection.

From M3, run `python3 demo_server.py echo-server` in one terminal and `python3 demo_server.py concurrent` in another. The expected output has four OK checks. This demo exercises connection concurrency. The team load test will separately check booking invariants.

Class references include Lecture 9 p. 6, Lecture 8 p. 8, Lab 5A cell 12, and Lab 5B cell 9 (listener backlog). OpenAI Codex assisted with implementation, review, and documentation.
