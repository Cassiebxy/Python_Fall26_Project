# PetStay M3

Reserved for Milestone 3.

## Concept map

| Concept | Where | Why it is needed here |
|---|---|---|
| Concurrent server — one thread per connection | [server.py, lines 22–47](server.py#L22-L47) | The listener starts a worker for each accepted socket and immediately returns to accept. A client waiting for a newline can stay connected while another client gets a reply. |
| Shared server state and socket I/O outside the critical section | [server.py, lines 11–19](server.py#L11-L19), [lines 61–66](server.py#L61-L66) | All workers receive the same state loaded at startup. Reading a line and sending its reply happen on the connection worker, outside the booking operation. Protection of the booking update belongs in the shared state module. |
| Worker shutdown and join | [server.py, lines 48–58](server.py#L48-L58) | Closing the listener stops new connections. Shutting down socket reads wakes workers waiting for a newline so the server can join them. |

[Xinyi’s demo instructions and class references](Concept_Map_Xinyi.md)
