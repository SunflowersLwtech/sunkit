"""Headless-shell driver shared by geometry.py --render, fontload.py and export-png.py.

Talks to the Playwright-cached chrome-headless-shell over --remote-debugging-pipe
(standard library only) and reads what the browser itself reports: the requests
it made, the fonts it registered, the pixels it drew. Nothing is injected into
the page source; helper code runs in an isolated world the page cannot touch.

* The page's own scripts DO run. Do not point these tools at untrusted HTML.
* External requests are blocked unless allow_network is set: all traffic goes to
  a local port nobody listens on, host names do not resolve, and WebRTC may not
  use UDP. Requests the page tried are still recorded.
* If the page navigates away (meta refresh, location = ...), that is an error:
  the result would be about another page. Anchors and a changed query string of
  the same file are fine, and so are up to MAX_RELOADS reloads. A page that
  keeps reloading itself is an error too: it never settles, so nothing is checked.
* The browser sandbox stays on. On Linux only, if the browser cannot start with
  its sandbox (containers, root), it is started again without it and a notice is
  printed.
* --use-mock-keychain --password-store=basic are always passed, otherwise macOS
  shows a keychain prompt on every launch.
"""

from __future__ import annotations

import fcntl
import glob
import json
import os
import re
import select
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

TIMEOUT_S = 90
VIRTUAL_TIME_MS = 8000
MAX_RELOADS = 3
EXTERNAL_SCHEMES = {"http", "https", "ws", "wss", "ftp"}


class BrowserError(RuntimeError):
    """The browser failed, hung or crashed: nothing was measured."""


class BrowserMissing(BrowserError):
    """No headless shell on this machine."""


def find_headless_shell() -> Path | None:
    """Newest Playwright-cached chrome-headless-shell; mac-arm64 first, then linux64."""
    for pattern in (
        "~/Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-mac-arm64/chrome-headless-shell",
        "~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
    ):
        found = []
        for p in glob.glob(os.path.expanduser(pattern)):
            m = re.search(r"chromium_headless_shell-(\d+)", p)
            if m and os.access(p, os.X_OK):
                found.append((int(m.group(1)), p))
        if found:
            return Path(max(found)[1])
    return None


MISSING_TEXT = (
    "no chrome-headless-shell in the Playwright cache (~/Library/Caches/ms-playwright or"
    " ~/.cache/ms-playwright). Install it with: python -m playwright install chromium-headless-shell"
)


class Page:
    """One page, loaded and settled. Use as a context manager."""

    def __init__(self, path: Path, allow_network: bool = False, timeout: float = TIMEOUT_S):
        self.url = Path(path).resolve().as_uri()
        self.allow_network = allow_network
        self.deadline = time.monotonic() + timeout
        self.timeout = timeout
        self.requests: dict[str, dict] = {}  # request id -> {url, type, failed}
        self.sockets: list[str] = []
        self.child_frames = 0
        self._opened = False
        self._loads = 0  # documents the main frame has shown
        self._loads_read = 0  # ... when evaluate() last ran
        self._id = 0
        self._buf = b""
        self._events: list[dict] = []
        self._proc = None
        self._fds: list[int] = []
        self._dead = None
        self._tmp = None

    # -- lifecycle -----------------------------------------------------------
    def __enter__(self) -> "Page":
        try:
            binary = find_headless_shell()
            if binary is None:
                raise BrowserMissing(MISSING_TEXT)
            self._tmp = tempfile.TemporaryDirectory(prefix="show-me-browser-")
            self._start(binary, sandbox=True)
            try:
                self.call("Browser.getVersion", session=False)
            except BrowserError:
                log = self._stderr()
                if not (sys.platform.startswith("linux") and re.search(r"sandbox", log, re.IGNORECASE)):
                    raise
                self._stop()
                print("NOTICE: this Linux system does not let the browser use its sandbox;"
                      " running it with --no-sandbox. Only open pages you trust.", file=sys.stderr)
                self._start(binary, sandbox=False)
                self.call("Browser.getVersion", session=False)
            self._load()
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        self._stop()
        if self._dead is not None:
            self._dead.close()
            self._dead = None
        if self._tmp is not None:
            try:
                self._tmp.cleanup()
            except OSError:
                pass  # a dying helper process may still be writing its profile
            self._tmp = None

    def _start(self, binary: Path, sandbox: bool) -> None:
        profile = tempfile.mkdtemp(dir=self._tmp.name)
        args = [
            str(binary), "--use-mock-keychain", "--password-store=basic", "--headless",
            "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--hide-scrollbars",
            "--disable-background-networking", "--dns-prefetch-disable",
            f"--user-data-dir={profile}", "--remote-debugging-pipe",
        ]
        if not sandbox:
            args.append("--no-sandbox")
        if not self.allow_network:
            if self._dead is None:
                # Bound but never listening: every connection is refused, and no
                # other process can take the port while we run.
                self._dead = socket.socket()
                self._dead.bind(("127.0.0.1", 0))
            args += [
                f"--proxy-server=http://127.0.0.1:{self._dead.getsockname()[1]}",
                "--proxy-bypass-list=<-loopback>",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            ]
        args.append("about:blank")
        child_in, our_out = os.pipe()
        our_in, child_out = os.pipe()

        def wire() -> None:  # the browser reads commands on fd 3 and answers on fd 4
            a = fcntl.fcntl(child_in, fcntl.F_DUPFD, 10)
            b = fcntl.fcntl(child_out, fcntl.F_DUPFD, 10)
            os.dup2(a, 3)
            os.dup2(b, 4)

        self._log = open(Path(self._tmp.name) / "stderr.txt", "wb")
        try:
            self._proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=self._log, preexec_fn=wire, pass_fds=(3, 4))
        except OSError as exc:
            os.close(our_out)
            os.close(our_in)
            raise BrowserError(f"headless shell did not start: {exc}") from None
        finally:
            os.close(child_in)
            os.close(child_out)
        self._fds = [our_in, our_out]
        self._buf = b""

    def _stop(self) -> None:
        if self._proc is not None:
            self._proc.kill()
            self._proc.wait()
            self._proc = None
        for fd in self._fds:
            os.close(fd)
        self._fds = []
        if getattr(self, "_log", None):
            self._log.close()
            self._log = None

    def _stderr(self) -> str:
        try:
            return (Path(self._tmp.name) / "stderr.txt").read_text(errors="replace")
        except OSError:
            return ""

    # -- protocol ------------------------------------------------------------
    def _read(self) -> dict:
        while b"\0" not in self._buf:
            left = self.deadline - time.monotonic()
            if left <= 0 or not select.select([self._fds[0]], [], [], left)[0]:
                raise BrowserError(f"headless shell timed out after {self.timeout:g}s (page hangs, or an external asset does)")
            chunk = os.read(self._fds[0], 1 << 20)
            if not chunk:
                self._proc.wait()
                raise BrowserError(f"headless shell exited early (exit {self._proc.returncode});"
                                   f" stderr tail: {self._stderr()[-300:].strip()!r}")
            self._buf += chunk
        raw, self._buf = self._buf.split(b"\0", 1)
        msg = json.loads(raw)
        self._note(msg)
        return msg

    def _note(self, msg: dict) -> None:
        method, p = msg.get("method"), msg.get("params", {})
        if method == "Network.requestWillBeSent":
            self.requests[p["requestId"]] = {"url": p["request"]["url"], "type": p.get("type", ""), "failed": ""}
        elif method == "Network.loadingFailed":
            if p["requestId"] in self.requests:
                self.requests[p["requestId"]]["failed"] = p.get("errorText") or "failed"
        elif method == "Network.responseReceived":
            if p["requestId"] in self.requests and p["response"].get("status", 200) >= 400:
                self.requests[p["requestId"]]["failed"] = f"HTTP {p['response']['status']}"
        elif method == "Network.webSocketCreated":
            self.sockets.append(p["url"])
        elif method == "Page.frameAttached":
            self.child_frames += 1
        elif method == "Page.frameNavigated" and self._opened and not p["frame"].get("parentId"):
            self._check_address(p["frame"].get("unreachableUrl") or p["frame"]["url"])
            self._loads += 1
        elif method in ("Inspector.targetCrashed", "Target.targetCrashed"):
            raise BrowserError("the page crashed the browser")

    def _check_address(self, url: str) -> None:
        """Raise unless url is still the file we opened (any query or #anchor)."""
        parts = urlsplit(url)
        path, ours = unquote(parts.path), unquote(urlsplit(self.url).path)
        same = parts.scheme == "file" and path == ours
        if not same and parts.scheme == "file":
            try:
                same = os.path.samefile(path, ours)
            except (OSError, ValueError):
                pass
        if not same:
            raise BrowserError(f"the page navigated away to {url[:200]}, so nothing was checked;"
                               " remove the redirect (meta refresh or a script that sets location)")

    def _still_here(self) -> None:
        """Events can arrive late, so ask the browser where the page is now."""
        history = self.call("Page.getNavigationHistory")
        self._check_address(history["entries"][history["currentIndex"]]["url"])

    def call(self, method: str, params: dict | None = None, session: bool = True) -> dict:
        self._id += 1
        msg = {"id": self._id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = self._session
        data = json.dumps(msg).encode() + b"\0"
        try:
            while data:
                data = data[os.write(self._fds[1], data):]
        except BrokenPipeError:
            pass  # the read below reports how the browser died
        while True:
            answer = self._read()
            if answer.get("id") == self._id:
                if "error" in answer:
                    raise BrowserError(f"{method}: {answer['error'].get('message')}")
                return answer.get("result", {})
            if "method" in answer:
                self._events.append(answer)

    def _next_event(self) -> str:
        while not self._events:
            msg = self._read()
            if "method" in msg:
                self._events.append(msg)
        return self._events.pop(0)["method"]

    def _run_time(self, budget_ms: int) -> None:
        """Let page timers run for budget_ms of virtual time, waiting for real fetches.

        A page that keeps reloading itself has no settled state to read (newer
        browsers even restart the budget with every document), so that is an error.
        """
        self._events.clear()
        self.call("Emulation.setVirtualTimePolicy",
                  {"policy": "pauseIfNetworkFetchesPending", "budget": budget_ms})
        while True:
            event = self._next_event()
            if self._loads > MAX_RELOADS + 1:
                raise BrowserError("the page keeps reloading itself, so nothing was checked;"
                                   " remove the refresh (meta refresh or a script that reloads)")
            if event == "Emulation.virtualTimeBudgetExpired":
                return

    def _load(self) -> None:
        target = self.call("Target.createTarget", {"url": "about:blank"}, session=False)["targetId"]
        self._session = self.call("Target.attachToTarget", {"targetId": target, "flatten": True},
                                  session=False)["sessionId"]
        for domain in ("Page", "Network", "Inspector"):
            self.call(f"{domain}.enable")
        self.call("Emulation.setVirtualTimePolicy", {"policy": "pause"})
        self._opened = True
        result = self.call("Page.navigate", {"url": self.url})
        if result.get("errorText"):
            raise BrowserError(f"page did not open: {result['errorText']}")
        self._frame = result["frameId"]
        self._run_time(VIRTUAL_TIME_MS)

    # -- what callers use ----------------------------------------------------
    def evaluate(self, function: str, *args):
        """Run a JS function in an isolated world and return its JSON value."""
        loading = "__still_loading__"
        expr = (f"document.readyState !== 'complete' ? '{loading}' :"
                f" ({function})({', '.join(json.dumps(a) for a in args)})")
        for attempt in range(5):
            try:
                world = self.call("Page.createIsolatedWorld", {"frameId": self._frame})["executionContextId"]
                out = self.call("Runtime.evaluate", {"expression": expr, "contextId": world,
                                                     "returnByValue": True, "awaitPromise": True})
                break
            except BrowserError as exc:  # the page reloaded itself between the two calls
                if attempt == 4 or not re.search(r"context (with specified id|was destroyed)", str(exc)):
                    raise
        if "exceptionDetails" in out:
            detail = out["exceptionDetails"]
            text = detail.get("exception", {}).get("description") or detail.get("text")
            raise BrowserError(f"helper script failed: {text}")
        self._still_here()
        if out["result"].get("value") == loading:
            raise BrowserError("the page was still loading (does it reload itself?), so nothing was checked")
        self._loads_read = self._loads
        return out["result"].get("value")

    def screenshot(self, width: int, height: int, scale: float) -> bytes:
        import base64
        self.call("Emulation.setDeviceMetricsOverride",
                  {"width": width, "height": height, "deviceScaleFactor": scale, "mobile": False})
        self._run_time(200)
        out = self.call("Page.captureScreenshot", {"format": "png"})
        self._still_here()
        if self._loads != self._loads_read:
            raise BrowserError("the page reloaded itself while it was being captured")
        return base64.b64decode(out["data"])

    def external(self) -> list[dict]:
        """Requests that leave this machine's files (http, https, ws, ...)."""
        found = [r for r in self.requests.values() if urlsplit(r["url"]).scheme in EXTERNAL_SCHEMES]
        return found + [{"url": u, "type": "WebSocket", "failed": ""} for u in self.sockets]

    def network_notice(self) -> str:
        """One line about blocked requests, or '' when there is nothing to say."""
        hosts = sorted({urlsplit(r["url"]).netloc for r in self.external()})
        if not hosts or self.allow_network:
            return ""
        return (f"blocked {len(self.external())} external request(s) to {', '.join(hosts)};"
                f" what they would load is missing here. Add --allow-network to let the page use the network.")
