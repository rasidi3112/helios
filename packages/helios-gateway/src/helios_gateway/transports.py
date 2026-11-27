from __future__ import annotations

import json
import queue
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any, Protocol

import httpx

from helios_core.mcp import METHOD_NOT_FOUND, PROTOCOL_VERSION, error_response, response

Message = dict[str, Any]


class TransportError(Exception):
    ...


class Transport(Protocol):
    protocol_version: str

    def request(self, message: Message, *, name: str | None = None) -> Message: ...

    def notify(self, message: Message) -> None: ...

    def close(self) -> None: ...


class InProcessTransport:
    def __init__(self, handler: Callable[[Message, dict[str, str]], Message | None]) -> None:
        self._handler = handler
        self.protocol_version = PROTOCOL_VERSION

    def request(self, message: Message, *, name: str | None = None) -> Message:
        headers = {"mcp-method": message["method"], **({"mcp-name": name} if name else {})}
        reply = self._handler(json.loads(json.dumps(message)), headers)
        if reply is None:
            raise TransportError(f"no response to {message['method']}")
        return reply

    def notify(self, message: Message) -> None:
        self._handler(json.loads(json.dumps(message)), {"mcp-method": message["method"]})

    def close(self) -> None:
        pass


_EOF = object()


class StdioTransport:
    def __init__(self, command: list[str], *, env: dict[str, str] | None = None, cwd: str | None = None,
                 timeout_s: float = 30.0) -> None:
        self.protocol_version = PROTOCOL_VERSION
        self._timeout = timeout_s
        self._proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1, env=env, cwd=cwd,
        )
        self._inbox: queue.Queue[Any] = queue.Queue()
        self._stderr: deque[str] = deque(maxlen=50)
        self._write_lock = threading.Lock()
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        assert self._proc.stdout is not None
        for line in self._proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self._inbox.put(json.loads(line))
            except json.JSONDecodeError:
                self._stderr.append(f"[non-JSON on stdout] {line[:200]}")
        self._inbox.put(_EOF)

    def _read_stderr(self) -> None:
        assert self._proc.stderr is not None
        for line in self._proc.stderr:
            self._stderr.append(line.rstrip())

    def _write(self, message: Message) -> None:
        assert self._proc.stdin is not None
        with self._write_lock:
            try:
                self._proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
                self._proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise TransportError(f"server process is not accepting input: {self.stderr_tail()}") from exc

    def request(self, message: Message, *, name: str | None = None) -> Message:
        self._write(message)
        deadline = time.monotonic() + self._timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TransportError(f"timed out waiting for {message['method']}")
            try:
                msg = self._inbox.get(timeout=remaining)
            except queue.Empty:
                continue
            if msg is _EOF:
                raise TransportError(f"server exited: {self.stderr_tail()}")
            if msg.get("id") == message.get("id") and ("result" in msg or "error" in msg):
                return msg
            if "method" in msg and "id" in msg:
                reply = response(msg["id"], {}) if msg["method"] == "ping" else error_response(
                    msg["id"], METHOD_NOT_FOUND, f"{msg['method']} is not supported by this client")
                self._write(reply)

    def notify(self, message: Message) -> None:
        self._write(message)

    def stderr_tail(self) -> str:
        return " | ".join(list(self._stderr)[-5:]) or "(no stderr output)"

    def close(self) -> None:
        if self._proc.poll() is None:
            if self._proc.stdin:
                self._proc.stdin.close()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(timeout=3)


class HttpTransport:
    def __init__(self, url: str, *, timeout_s: float = 30.0, client: httpx.Client | None = None) -> None:
        self.url = url
        self.protocol_version = PROTOCOL_VERSION
        self.session_id: str | None = None
        self._client = client or httpx.Client(timeout=timeout_s)

    def _headers(self, method: str, name: str | None) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Mcp-Method": method,
            "MCP-Protocol-Version": self.protocol_version,
        }
        if name:
            headers["Mcp-Name"] = name
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def _post(self, message: Message, name: str | None) -> httpx.Response:
        try:
            resp = self._client.post(self.url, content=json.dumps(message, ensure_ascii=False).encode("utf-8"),
                                     headers=self._headers(message["method"], name))
        except httpx.HTTPError as exc:
            raise TransportError(f"HTTP request to {self.url} failed: {exc}") from exc
        if sid := resp.headers.get("Mcp-Session-Id"):
            self.session_id = sid
        return resp

    def request(self, message: Message, *, name: str | None = None) -> Message:
        resp = self._post(message, name)
        ctype = resp.headers.get("content-type", "")
        try:
            if ctype.startswith("text/event-stream"):
                for block in resp.text.split("\n\n"):
                    data = "\n".join(line[5:].lstrip() for line in block.splitlines() if line.startswith("data:"))
                    if data:
                        msg = json.loads(data)
                        if msg.get("id") == message.get("id"):
                            return msg
                raise TransportError("event stream ended without a response")
            return resp.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise TransportError(f"HTTP {resp.status_code} from {self.url} is not JSON-RPC") from exc

    def notify(self, message: Message) -> None:
        resp = self._post(message, None)
        if resp.status_code >= 400:
            raise TransportError(f"notification {message['method']} rejected with HTTP {resp.status_code}")

    def close(self) -> None:
        self._client.close()
