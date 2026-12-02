import hmac
import http.client
import json
import os
import socket
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

MAX_BODY = 1_048_576


class Fault(Exception):
    def __init__(self, kind, message, status=400, retryable=False, details=None):
        super().__init__(message)
        self.kind, self.message, self.status = kind, message, status
        self.retryable = retryable
        self.details = details

    def as_dict(self):
        return {"v": 0, "error": {"kind": self.kind, "message": self.message,
                                  "retryable": self.retryable,
                                  **({"details": self.details} if self.details is not None else {})}}


class UnixProxyHTTPSHandler(urllib.request.HTTPSHandler):
    """HTTP CONNECT through an SSH-forwarded Unix socket; TLS remains end-to-end."""
    def __init__(self, path):
        super().__init__()
        self.path = path

    def https_open(self, req):
        path = self.path
        class Connection(http.client.HTTPSConnection):
            def connect(self):
                if not self._tunnel_host:
                    raise ValueError("Unix provider proxy requires HTTPS CONNECT")
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    sock.settimeout(self.timeout)
                    sock.connect(path)
                    self.sock = sock
                    self._tunnel()
                    self.sock = self._context.wrap_socket(sock, server_hostname=self._tunnel_host)
                except BaseException:
                    sock.close()
                    raise
        return self.do_open(Connection, req, context=self._context)


class RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Fixed RPC endpoints must never forward bearer credentials to a new URL.
        return None


def request_json(url, body=None, token="", timeout=40, proxy_url="", proxy_socket=""):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, headers=headers)
    # Explicit opt-in for the provider only. Internal calls never inherit proxies.
    if proxy_url and proxy_socket:
        raise ValueError("Choose one provider proxy transport")
    proxies = {"https": proxy_url or "http://localhost"} if proxy_url or proxy_socket else {}
    handlers = [urllib.request.ProxyHandler(proxies), RejectRedirects()]
    if proxy_socket:
        handlers.append(UnixProxyHTTPSHandler(proxy_socket))
    opener = urllib.request.build_opener(*handlers)
    try:
        with opener.open(req, timeout=timeout) as response:
            raw = response.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                raise Fault("transport", "Response exceeds size limit", 502)
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read(MAX_BODY))["error"]
            if not isinstance(err, dict) or not isinstance(err.get("kind"), str) or not isinstance(err.get("message"), str):
                raise ValueError("Unexpected error format")
            raise Fault(err["kind"], err["message"], exc.code, err.get("retryable", False), err.get("details"))
        except (ValueError, KeyError, TypeError):
            raise Fault("transport", f"HTTP {exc.code}: server returned an unexpected error format; check the server address and port",
                        exc.code, exc.code >= 500) from None
        finally:
            exc.close()
    except (OSError, ValueError, urllib.error.URLError):
        raise Fault("transport", "Upstream unavailable or invalid response", 502, True) from None


class Remote:
    def __init__(self, url, token, timeout=40):
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout

    def __call__(self, op, **args):
        return request_json(self.url + "/v0", {"v": 0, "op": op, **args},
                            self.token, self.timeout)


    def execute(self, *, on_event=None, **args):
        """Consume the manager's resumable operation event stream; never retry start.

        A failed start response can hide execution, so callers retain their operation
        ID for explicit reconciliation. Read-only event fetches can be repeated.
        """
        import time
        accepted = self("start", **args)
        cursor = accepted["after"]
        deadline = time.monotonic() + args["timeout_s"] + 40
        while time.monotonic() < deadline:
            for event in self("events", session_id=args["session_id"], after=cursor)["events"]:
                if event["seq"] <= cursor:
                    continue
                cursor = event["seq"]
                if event["operation_id"] != args["operation_id"]:
                    continue
                if on_event:
                    on_event(event)
                if event["type"] == "result":
                    return event["result"]
        raise Fault("transport", "Sandbox event stream did not produce a terminal result; reconcile the operation ID", 504)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, handler, bind_and_activate=True, *, max_connections=64):
        if type(max_connections) is not int or not 1 <= max_connections <= 64:
            raise ValueError("HTTP connection capacity must be between 1 and 64")
        self._connection_slots = threading.BoundedSemaphore(max_connections)
        super().__init__(server_address, handler, bind_and_activate)

    def process_request(self, request, client_address):
        if not self._connection_slots.acquire(blocking=False):
            raw = json.dumps(Fault("busy", "HTTP connection capacity reached", 503, True).as_dict()).encode()
            response = (b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n"
                        b"Content-Type: application/json\r\nContent-Length: " + str(len(raw)).encode()
                        + b"\r\n\r\n" + raw)
            try:
                request.settimeout(0.2)
                request.sendall(response)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._connection_slots.release()
            self.shutdown_request(request)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connection_slots.release()


def make_server(app, token, host="0.0.0.0", port=8000, *, max_connections=64):
    identities = token if isinstance(token, dict) else {"default": token}
    if (not identities or any(not isinstance(name, str) or not name or
            not isinstance(secret, str) or not secret for name, secret in identities.items())
            or len(set(identities.values())) != len(identities)):
        raise ValueError("Authentication requires distinct nonempty tokens and identity names")

    acquire_request = getattr(app, "acquire_request", None)
    release_request = getattr(app, "release_request", None)
    if ((acquire_request is None) != (release_request is None)
            or acquire_request is not None and (not callable(acquire_request) or not callable(release_request))):
        raise ValueError("HTTP request admission requires paired acquire/release methods")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            self.connection.settimeout(45)

        def log_message(self, *_):
            pass  # Do not log tokens, query strings, or user content.

        def send_json(self, value, status=200):
            raw = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def authenticate(self):
            supplied = self.headers.get("Authorization", "").encode("utf-8")
            principal = None
            for name, secret in identities.items():
                if hmac.compare_digest(supplied, ("Bearer " + secret).encode("utf-8")):
                    principal = name
            if principal is None:
                raise Fault("auth", "Invalid bearer token", 401)
            return principal

        @contextmanager
        def admitted_request(self, principal):
            if acquire_request is None:
                yield
                return
            acquire_request(principal)
            try:
                yield
            finally:
                release_request(principal)

        def send_fault(self, fault):
            self.close_connection = True
            try:
                self.send_json(fault.as_dict(), fault.status)
            except (BrokenPipeError, ConnectionResetError, socket.timeout):
                pass

        def do_GET(self):
            try:
                path = urlsplit(self.path)
                if path.path == "/health":
                    self.send_json(app.health())
                    return
                principal = self.authenticate()
                with self.admitted_request(principal):
                    if path.path != "/v0/events" or not hasattr(app, "events"):
                        raise Fault("validation", "Unknown endpoint", 404)
                    query = parse_qs(path.query)
                    sid = query.get("session_id", [""])[0]
                    try:
                        after = int(query.get("after", ["0"])[0])
                        if after < 0:
                            raise ValueError()
                    except ValueError:
                        raise Fault("validation", "Invalid event cursor") from None
                    # A finite SSE response; reconnect with the last event ID.
                    events = (app.events_authenticated(sid, after, principal)
                              if hasattr(app, "events_authenticated") else app.events(sid, after))
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.close_connection = True
                    for event in events:
                        self.wfile.write((f"id: {event['seq']}\nevent: {event['type']}\n"
                                          f"data: {json.dumps(event)}\n\n").encode())
                        self.wfile.flush()
                    self.wfile.write(b": reconnect\n\n")
            except Fault as exc:
                self.send_fault(exc)
            except (BrokenPipeError, ConnectionResetError, socket.timeout):
                self.close_connection = True

        def do_POST(self):
            try:
                principal = self.authenticate()
                with self.admitted_request(principal):
                    if self.path != "/v0":
                        raise Fault("validation", "Unknown endpoint", 404)
                    try:
                        size = int(self.headers.get("Content-Length", "0"))
                    except ValueError:
                        raise Fault("validation", "Invalid Content-Length") from None
                    if not 0 < size <= MAX_BODY:
                        raise Fault("validation", "Invalid request size", 413)
                    try:
                        body = json.loads(self.rfile.read(size))
                    except (ValueError, UnicodeDecodeError):
                        raise Fault("validation", "Invalid JSON") from None
                    if not isinstance(body, dict) or type(body.get("v")) is not int or body["v"] != 0:
                        raise Fault("validation", "Expected protocol v=0")
                    self.send_json(app.dispatch_authenticated(body, principal)
                                   if hasattr(app, "dispatch_authenticated") else app.dispatch(body))
            except Fault as exc:
                self.send_fault(exc)
            except (BrokenPipeError, ConnectionResetError, socket.timeout):
                self.close_connection = True
            except Exception:
                self.send_fault(Fault("sandbox", "Internal service error", 500))

    return Server((host, port), Handler, max_connections=max_connections)


def serve(app, token):
    import signal
    server = make_server(app, token, port=int(os.getenv("PORT", "8000")))

    def stop(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        if hasattr(app, "close"):
            app.close()
