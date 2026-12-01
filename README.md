# PetStay

A command-line pet boarding system: check nightly availability for cats and dogs, book a stay, and cancel a reservation. Each milestone builds on the previous one and has its own folder, README, and concept maps.

- [M1](M1/README.md): booking rules, custom exceptions, JSON save and load, and a runnable demo.
- [M2](M2/README.md): TCP client and server with one JSON request per line; the server owns the state and saves every change before confirming it.
- [M3](M3/README.md): concurrent clients (one thread per connection), one lock for consistent bookings, a background operation log, and a 20-client load test.

## Quick start

Python 3.7 or later, no third-party packages. Run the latest version from M3 in two terminals:

```sh
cd M3
python3 server.py
```

```sh
cd M3
python3 client.py availability dog 2026-12-01 2026-12-03
```

See each milestone's README for all commands and demos.

Team: Xinyi, Kyrie, Yizhen, Anita.
