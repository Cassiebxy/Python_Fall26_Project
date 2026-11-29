"""TCP connections and line-by-line requests for PetStay."""

import socket
import threading

# Xinyi: server connections and message framing
# AI assistance: OpenAI Codex helped implement.
ADDR = ("127.0.0.1", 5050)


def handle(conn, state, process_line, send):
    """Read one complete request at a time on this connection."""
    with conn.makefile("rb") as requests:
        for line in requests:
            if not line.endswith(b"\n"):
                # Client disconnected before finishing this request.
                return
            reply = process_line(line, state)
            send(conn, reply)


def serve_connection(conn, state, process_line, send):
    """One worker owns this socket until its client disconnects."""
    with conn:
        try:
            handle(conn, state, process_line, send)
        except ConnectionError:
            return


def serve(state, process_line, send, address=ADDR):
    """Accept clients without waiting for another client to finish."""
    # L9 p.6 and Lab 5A cell 12: start one thread per connection.
    workers = {}
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(address)
        listener.listen(64)  # Lab 5B cell 9: pending connection backlog
        print(f"PetStay listening on {listener.getsockname()}", flush=True)
        try:
            while True:
                conn, _ = listener.accept()
                workers = {t: sock for t, sock in workers.items() if t.is_alive()}
                worker = threading.Thread(target=serve_connection,
                                          args=(conn, state, process_line, send))
                workers[worker] = conn
                worker.start()
        finally:
            listener.close()
            # Wake readers waiting for a newline before joining their threads.
            for sock in workers.values():
                try:
                    sock.shutdown(socket.SHUT_RD)
                except OSError:
                    pass
            for worker in workers:
                if worker.ident is not None:
                    worker.join()


def main():
    from protocol import process_line, send
    from state import load_state

    state = load_state()   # shared by all connections
    serve(state, process_line, send)


if __name__ == "__main__":
    main()

