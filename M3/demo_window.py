"""Run a local browser demo that streams the existing M3 load test."""
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Timer

PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PetStay | Booking demo</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f5f3eb;color:#173832;font:18px system-ui,sans-serif}
main{max-width:1350px;margin:auto;padding:clamp(24px,4vw,64px)}
header,.heading{display:flex;align-items:center;justify-content:space-between;gap:18px;flex-wrap:wrap}
h1{font:clamp(44px,6vw,84px) Georgia,serif;margin:0;letter-spacing:-.055em}
h2,h3,p{margin:0}.sub{margin:12px 0 26px}
button{border:0;border-radius:12px;background:#17443b;color:white;padding:15px 22px;font:inherit;font-weight:700;cursor:pointer}
button:disabled{opacity:.65;cursor:wait}
:focus-visible{outline:3px solid #b45d2e;outline-offset:4px}
.grid{display:grid;grid-template-columns: .9fr 1.1fr;gap:20px}
article{background:#fffef9;border:1px solid #dddcd0;border-radius:20px;padding:22px;min-width:0}
.nights,.counts{display:grid;grid-template-columns:repeat(2,1fr);gap:12px;margin:16px 0}
.nights div,.counts div{background:#e9eee5;border-radius:12px;padding:12px}
.counts{grid-template-columns:repeat(3,1fr);font-size:.84rem}
strong{display:block;font-size:2rem;line-height:1.15}
pre{background:#162e2b;color:#f2f8ef;border-radius:12px;padding:14px;height:305px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;font:16px/1.5 ui-monospace,monospace}
#status{font-weight:700;margin:16px 0;min-height:1.4em}.fail{color:#a13427}
small{font-size:.85rem}
@media(max-width:850px){.grid{grid-template-columns:1fr}}
</style>
<main>
<header><h1>PetStay</h1><button id="run">Run load test</button></header>
<p class="sub">20 clients compete for the last dog spot across two nights.</p>
<div class="grid">
<article>
<div class="heading"><h2>Availability</h2><small id="round">Round —</small></div>
<div class="nights">
<div>December 1<strong id="first">—</strong><small>spots left</small></div>
<div>December 2<strong id="second">—</strong><small>spots left</small></div>
</div>
<h3>Concurrent booking</h3><div id="booking" class="counts"></div>
<h3>Concurrent cancellation</h3><div id="cancellation" class="counts"></div>
<p id="status" role="status">Ready to run</p>
</article>
<article><h2>Live test output</h2><pre id="log" tabindex="0">$ python -B -u load_test.py</pre></article>
</div>
</main>
<script>
const byId = id => document.getElementById(id);
const run = byId('run'), log = byId('log'), status = byId('status');
const command = '$ python -B -u load_test.py';
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
function counts(id, values = ['—', '—', '—']) {
  const labels = ['Succeeded', 'Expected rejections', 'Unexpected errors'];
  byId(id).replaceChildren(...labels.map((label, index) => {
    const card = document.createElement('div'), number = document.createElement('strong');
    number.textContent = values[index];
    card.append(number, label);
    return card;
  }));
}
function resetCounts() { counts('booking'); counts('cancellation'); }
function availability(first, second) {
  byId('first').textContent = first;
  byId('second').textContent = second;
}
resetCounts();
run.onclick = async () => {
  run.disabled = true;
  status.className = '';
  status.textContent = 'Running…';
  byId('round').textContent = 'Round —';
  log.textContent = command;
  resetCounts();
  availability('—', '—');
  let phase = '', summary = '', exitCode = null, failure = '';
  async function show(line) {
    if (line.startsWith('@exit ')) { exitCode = Number(line.slice(6)); return; }
    log.textContent += '\\n' + line;
    log.scrollTop = log.scrollHeight;
    if (line.startsWith('Round ')) {
      byId('round').textContent = line;
      resetCounts();
      phase = 'fresh';
    }
    const result = line.match(/Concurrent (booking|cancellation): success=(\\d+), expected rejection=(\\d+), unexpected error=(\\d+)/);
    if (result) {
      phase = result[1];
      counts(phase, result.slice(2));
    }
    const dog = line.match(/dog: remaining=\\{'2026-12-01': (\\d+), '2026-12-02': (\\d+)\\}/);
    if (dog && phase) {
      availability(dog[1], dog[2]);
      phase = '';
      await pause(850);
    }
    if (line.startsWith('Summary:')) summary = line.slice(9);
    if (line.trim().startsWith('FAIL:')) failure = line.trim().slice(6);
  }
  try {
    const response = await fetch('/run', {method:'POST'});
    if (!response.ok) throw Error(await response.text());
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let pending = '';
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      const lines = (pending + value).split('\\n');
      pending = lines.pop();
      for (const line of lines) await show(line);
    }
    if (pending) await show(pending);
    if (exitCode !== 0 || !summary) throw Error(failure || summary || 'Test ended without a result.');
    status.textContent = 'PASS · ' + summary;
  } catch (error) {
    status.className = 'fail';
    status.textContent = 'FAIL · ' + error.message;
  } finally {
    run.disabled = false;
    run.textContent = 'Run again';
  }
};
</script>
</html>
"""
RUNNING = Lock()
DIRECTORY = Path(__file__).resolve().parent


class DemoHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(PAGE.encode())

    def do_POST(self):
        if self.path != "/run":
            self.send_error(404)
            return
        if self.headers.get("Origin") != f"http://127.0.0.1:{self.server.server_port}":
            self.send_error(403)
            return
        if not RUNNING.acquire(blocking=False):
            self.send_error(409, "A test is already running")
            return
        try:
            self.stream_test()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            RUNNING.release()

    def stream_test(self):
        with subprocess.Popen(
            [sys.executable, "-B", "-u", "load_test.py"],
            cwd=DIRECTORY,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        ) as test:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                for line in test.stdout:
                    self.wfile.write(line)
                self.wfile.write(f"@exit {test.wait()}\n".encode())
            finally:
                if test.poll() is None:
                    test.terminate()


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), DemoHandler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(url, flush=True)
        if "--no-browser" not in sys.argv:
            Timer(0.25, webbrowser.open, args=(url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
