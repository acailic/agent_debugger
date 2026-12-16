"""JSON-RPC 2.0 clients for the single upstream MCP server.

Two transports are supported, both pinned to newline/JSON message framing
and protocol 2025-06-18:

- :class:`StdioUpstream` — the MCP server spawned as a subprocess
  (newline-delimited JSON, one message per line).
- :class:`HttpUpstream` — a remote MCP server over streamable HTTP
  (JSON-RPC POST; responses as ``application/json`` or ``text/event-stream``;
  ``Mcp-Session-Id`` carried from the initialize handshake).

Failure semantics are deliberately narrow for both: any timeout or transport
loss *after a request was sent* raises :class:`UpstreamLost`.  The caller
must record the outcome as unknown and must never retry the forwarded
mutation — neither client retries on its own.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from queue import Empty, Queue
from typing import Any

import httpx

from evidence.schema import MCP_PROTOCOL_VERSION

__all__ = ["HttpUpstream", "StdioUpstream", "UpstreamLost"]

#: Sentinel the reader thread enqueues when stdout reaches EOF.
_EOF = object()


class UpstreamLost(RuntimeError):
    """The upstream timed out or died after a request was sent.

    The request may or may not have been applied — the outcome is
    unknown, which is exactly what the gateway records.
    """


class StdioUpstream:
    """Client for one MCP server spawned as a subprocess over stdio."""

    def __init__(self, command: list[str], timeout_s: float = 5.0) -> None:
        self.timeout_s = timeout_s
        self._next_id = 0
        self._write_lock = threading.Lock()
        self._closed = False
        self._proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
        )
        self._responses: Queue[Any] = Queue()
        self._reader = threading.Thread(
            target=self._read_loop, name="stdio-upstream-reader", daemon=True
        )
        self._reader.start()

    # -- plumbing ---------------------------------------------------------

    def _read_loop(self) -> None:
        assert self._proc.stdout is not None
        for line in self._proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                # Tolerate stray non-JSON output on stdout; only responses
                # (messages carrying an id) are interesting here.
                continue
            if isinstance(message, dict) and "id" in message:
                self._responses.put(message)
        self._responses.put(_EOF)

    def _send(self, message: dict[str, Any]) -> None:
        assert self._proc.stdin is not None
        self._proc.stdin.write(json.dumps(message) + "\n")
        self._proc.stdin.flush()

    def _send_message(self, message: dict[str, Any], what: str) -> None:
        if self._closed:
            raise UpstreamLost(f"cannot send {what}: upstream client already closed")
        with self._write_lock:
            try:
                self._send(message)
            except OSError as exc:
                raise UpstreamLost(f"failed to send {what}: {exc}") from exc

    # -- public API ---------------------------------------------------------

    def request(
        self, method: str, params: dict[str, Any], timeout_s: float | None = None
    ) -> dict[str, Any]:
        """Send a JSON-RPC request and return the full response object.

        Raises :class:`UpstreamLost` on timeout or EOF after the send —
        never retries.
        """
        with self._write_lock:
            if self._closed:
                raise UpstreamLost(f"cannot call {method!r}: upstream client already closed")
            self._next_id += 1
            request_id = self._next_id
            message = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
            try:
                self._send(message)
            except OSError as exc:
                raise UpstreamLost(f"failed to send {method!r}: {exc}") from exc

        timeout = self.timeout_s if timeout_s is None else timeout_s
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise UpstreamLost(f"timeout waiting for response to {method!r}")
            try:
                item = self._responses.get(timeout=remaining)
            except Empty as exc:
                raise UpstreamLost(f"timeout waiting for response to {method!r}") from exc
            if item is _EOF:
                raise UpstreamLost(f"upstream closed the stream before answering {method!r}")
            if item.get("id") == request_id:
                return item
            # A response to an older (already-failed) request: drop it.

    def notify(self, method: str, params: dict[str, Any]) -> None:
        """Send a notification; no response is expected."""
        self._send_message(
            {"jsonrpc": "2.0", "method": method, "params": params}, f"notification {method!r}"
        )

    def initialize(
        self, client_info: dict[str, Any], timeout_s: float | None = None
    ) -> dict[str, Any]:
        """MCP handshake: ``initialize`` with the pinned protocol version,
        then ``notifications/initialized``.  Returns the server's result."""
        response = self.request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": client_info,
            },
            timeout_s=timeout_s,
        )
        if response.get("error") is not None:
            raise UpstreamLost(f"upstream initialize failed: {response['error']!r}")
        self.notify("notifications/initialized", {})
        return response.get("result") or {}

    def close(self) -> None:
        """Terminate the server: SIGTERM, wait, kill on hang.  Idempotent."""
        if self._closed:
            return
        self._closed = True
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(timeout=3.0)
        for stream in (self._proc.stdin, self._proc.stdout):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
        self._reader.join(timeout=1.0)

    def __enter__(self) -> StdioUpstream:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


class HttpUpstream:
    """Client for one remote MCP server over streamable HTTP.

    JSON-RPC messages are POSTed to ``url``; responses come back either as a
    single ``application/json`` body or as a ``text/event-stream`` whose
    ``data:`` messages carry the JSON-RPC responses.  The ``Mcp-Session-Id``
    header issued by the initialize handshake is echoed on every later
    request.  Same failure contract as :class:`StdioUpstream`: any transport
    loss or timeout *after the request was sent* raises :class:`UpstreamLost`,
    and nothing is ever retried.

    Authentication headers are supplied by the caller (the runtime resolves
    the bearer token from the environment; it is never stored here).
    """

    def __init__(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout_s: float = 5.0,
    ) -> None:
        self.url = url
        self.timeout_s = timeout_s
        self._session_id: str | None = None
        self._next_id = 0
        self._closed = False
        self._lock = threading.Lock()
        self._client = httpx.Client(timeout=timeout_s)
        self._client.headers.update(
            {
                "accept": "application/json, text/event-stream",
                "content-type": "application/json",
                "mcp-protocol-version": MCP_PROTOCOL_VERSION,
            }
        )
        if headers:
            self._client.headers.update(headers)

    # -- plumbing ---------------------------------------------------------

    def _request_headers(self) -> dict[str, str]:
        return {"mcp-session-id": self._session_id} if self._session_id else {}

    def _capture_session(self, response: httpx.Response) -> None:
        session_id = response.headers.get("mcp-session-id")
        if session_id:
            self._session_id = session_id

    @staticmethod
    def _pick_response(body: Any, request_id: int) -> dict[str, Any] | None:
        """Find the JSON-RPC response for *request_id* in a body or batch."""
        candidates = body if isinstance(body, list) else [body]
        for item in candidates:
            if isinstance(item, dict) and item.get("id") == request_id:
                return item
        return None

    @staticmethod
    def _iter_sse_messages(response: httpx.Response):
        """Yield the parsed JSON payloads of an SSE response."""
        data_lines: list[str] = []
        for raw_line in response.iter_lines():
            line = raw_line.rstrip("\r")
            if not line:
                if data_lines:
                    payload = "\n".join(data_lines)
                    data_lines = []
                    try:
                        yield json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                continue
            if line.startswith(":") or not line.startswith("data:"):
                continue
            data_lines.append(line[len("data:"):].lstrip())
        if data_lines:
            yield json.loads("\n".join(data_lines))

    # -- public API ---------------------------------------------------------

    def request(
        self, method: str, params: dict[str, Any], timeout_s: float | None = None
    ) -> dict[str, Any]:
        """Send a JSON-RPC request and return the matching response object.

        Raises :class:`UpstreamLost` on any transport failure after the send,
        on a non-2xx HTTP status, or when the response stream ends without an
        answer.  Never retries.
        """
        if self._closed:
            raise UpstreamLost(f"cannot call {method!r}: upstream client already closed")
        with self._lock:
            self._next_id += 1
            request_id = self._next_id
        message = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        timeout = self.timeout_s if timeout_s is None else timeout_s

        found: dict[str, Any] | None = None
        try:
            with self._client.stream(
                "POST",
                self.url,
                json=message,
                headers=self._request_headers(),
                timeout=timeout,
            ) as response:
                self._capture_session(response)
                if response.status_code >= 400:
                    response.read()
                    raise UpstreamLost(
                        f"upstream answered HTTP {response.status_code} to {method!r}"
                    )
                content_type = (
                    response.headers.get("content-type", "").split(";")[0].strip().lower()
                )
                if content_type == "application/json":
                    found = self._pick_response(json.loads(response.read()), request_id)
                elif content_type == "text/event-stream":
                    for payload in self._iter_sse_messages(response):
                        candidate = self._pick_response(payload, request_id)
                        if candidate is not None:
                            found = candidate
                            break
                else:
                    body = response.read()
                    if not body:
                        raise UpstreamLost(f"empty response to {method!r}")
                    found = self._pick_response(json.loads(body), request_id)
        except UpstreamLost:
            raise
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            raise UpstreamLost(f"upstream transport failed during {method!r}: {exc}") from exc

        if found is None:
            raise UpstreamLost(f"upstream answered without a response to {method!r}")
        return found

    def notify(self, method: str, params: dict[str, Any]) -> None:
        """Send a notification; no JSON-RPC response is expected."""
        if self._closed:
            raise UpstreamLost(f"cannot notify {method!r}: upstream client already closed")
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        try:
            response = self._client.post(
                self.url, json=message, headers=self._request_headers()
            )
        except httpx.HTTPError as exc:
            raise UpstreamLost(f"failed to send notification {method!r}: {exc}") from exc
        self._capture_session(response)
        if response.status_code >= 400:
            raise UpstreamLost(
                f"upstream answered HTTP {response.status_code} to notification {method!r}"
            )

    def initialize(
        self, client_info: dict[str, Any], timeout_s: float | None = None
    ) -> dict[str, Any]:
        """MCP handshake over HTTP: ``initialize`` then
        ``notifications/initialized``.  Returns the server's result."""
        response = self.request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": client_info,
            },
            timeout_s=timeout_s,
        )
        if response.get("error") is not None:
            raise UpstreamLost(f"upstream initialize failed: {response['error']!r}")
        self.notify("notifications/initialized", {})
        return response.get("result") or {}

    def close(self) -> None:
        """Close the HTTP client.  Idempotent."""
        if self._closed:
            return
        self._closed = True
        self._client.close()
