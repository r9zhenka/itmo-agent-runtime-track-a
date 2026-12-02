"""Real loopback HTTP admission tests; no LLM, Docker, or host accounts."""
import http.client
import json
import socket
from socketserver import BaseRequestHandler
import threading
import time
import unittest
from unittest.mock import patch

from runtime.common import Server, make_server
from runtime.gateway import Gateway


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return bool(predicate())


def capacity_restored(server, capacity):
    acquired = 0
    try:
        while acquired < capacity and server._connection_slots.acquire(blocking=False):
            acquired += 1
        return acquired == capacity
    finally:
        for _ in range(acquired):
            server._connection_slots.release()


class HarnessFixture:
    def __init__(self):
        self.poll_gate = threading.Event()
        self.poll_gate.set()
        self.poll_entered = threading.Event()
        self.fail = False
        self.poll_calls = 0

    def __call__(self, op, **args):
        if self.fail:
            raise RuntimeError("fixture upstream failed")
        if op == "events":
            self.poll_calls += 1
            self.poll_entered.set()
            if not self.poll_gate.wait(3):
                raise RuntimeError("fixture poll was not released")
            return {"events": []}
        return {"v": 0, "conversations": []}


class RequestAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.harness = HarnessFixture()
        self.gateway = Gateway(self.harness, request_limit=4)
        self.gateway.owners["session-a"] = {"owner": "alice", "closed": False}
        self.http = make_server(self.gateway, {"alice": "token-a", "bob": "token-b"}, "127.0.0.1", 0)
        self.thread = threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.01})
        self.thread.start()
        self.sockets = []

    def tearDown(self):
        self.harness.poll_gate.set()
        for sock in self.sockets:
            sock.close()
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(3)
        self.assertFalse(self.thread.is_alive())
        self.assertTrue(wait_for(lambda: capacity_restored(self.http, 64)))
        self.assertEqual(self.gateway._active_requests, {})

    def connection(self, headers):
        sock = socket.create_connection(self.http.server_address, timeout=2)
        self.sockets.append(sock)
        sock.sendall(headers.encode())
        return sock

    def response(self, sock):
        response = http.client.HTTPResponse(sock)
        response.begin()
        data = response.read()
        status = response.status
        response.close()
        return status, data

    def slow_post(self, token="token-a"):
        return self.connection("POST /v0 HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer " + token
                               + "\r\nContent-Length: 1000\r\nConnection: close\r\n\r\n")

    def complete_post(self, token="token-b", raw=None):
        raw = b'{"v":0,"op":"history_list"}' if raw is None else raw
        sock = self.connection("POST /v0 HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer " + token
                               + "\r\nContent-Length: " + str(len(raw)) + "\r\nConnection: close\r\n\r\n")
        sock.sendall(raw)
        return self.response(sock)

    def test_four_slow_alice_bodies_do_not_block_bob_or_read_fifth_body(self):
        for _ in range(4):
            self.slow_post()
        self.assertTrue(wait_for(lambda: self.gateway._active_requests.get("alice") == 4))
        started = time.monotonic()
        status, body = self.response(self.slow_post())
        self.assertEqual(status, 429)
        self.assertTrue(json.loads(body)["error"]["retryable"])
        self.assertLess(time.monotonic() - started, 1)
        self.assertEqual(self.gateway._active_requests.get("alice"), 4)
        status, _ = self.complete_post()
        self.assertEqual(status, 200)

    def test_authentication_still_precedes_slots_and_body_validation(self):
        for _ in range(4):
            self.slow_post()
        self.assertTrue(wait_for(lambda: self.gateway._active_requests.get("alice") == 4))
        sock = self.connection("POST /v0 HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer wrong\r\n"
                               "Content-Length: invalid\r\nConnection: close\r\n\r\n")
        self.assertEqual(self.response(sock)[0], 401)
        self.assertEqual(self.gateway._active_requests.get("alice"), 4)
        health = self.connection("GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
        self.assertEqual(self.response(health)[0], 200)

    def test_eof_and_disconnect_release_request_and_connection_slots(self):
        slow = self.slow_post()
        self.assertTrue(wait_for(lambda: self.gateway._active_requests.get("alice") == 1))
        slow.shutdown(socket.SHUT_WR)
        self.assertEqual(self.response(slow)[0], 400)
        self.assertTrue(wait_for(lambda: not self.gateway._active_requests))
        disconnected = self.slow_post()
        self.assertTrue(wait_for(lambda: self.gateway._active_requests.get("alice") == 1))
        disconnected.close()
        self.assertTrue(wait_for(lambda: not self.gateway._active_requests))
        self.assertEqual(self.complete_post("token-a")[0], 200)

    def test_validation_and_upstream_exception_release_slots(self):
        self.assertEqual(self.complete_post("token-a", b"invalid")[0], 400)
        self.assertTrue(wait_for(lambda: not self.gateway._active_requests))
        self.harness.fail = True
        self.assertEqual(self.complete_post("token-a")[0], 500)
        self.assertTrue(wait_for(lambda: not self.gateway._active_requests))
        self.harness.fail = False
        self.assertEqual(self.complete_post("token-a")[0], 200)

    def test_sse_slot_is_held_before_poll_and_released_on_disconnect(self):
        self.gateway.request_limit = 1
        self.harness.poll_gate.clear()
        header = "GET /v0/events?session_id=session-a&after=0 HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer token-a\r\nConnection: close\r\n\r\n"
        first = self.connection(header)
        self.assertTrue(self.harness.poll_entered.wait(2))
        self.assertEqual(self.gateway._active_requests.get("alice"), 1)
        self.assertEqual(self.response(self.connection(header))[0], 429)
        self.assertEqual(self.harness.poll_calls, 1)
        self.assertEqual(self.complete_post("token-b")[0], 200)
        first.close()
        self.harness.poll_gate.set()
        self.assertTrue(wait_for(lambda: not self.gateway._active_requests))
        status, data = self.response(self.connection(header))
        self.assertEqual(status, 200)
        self.assertIn(b": reconnect", data)

    def test_legacy_none_has_no_per_identity_slot_accounting(self):
        self.gateway.request_limit = None
        for _ in range(6):
            self.slow_post()
        self.assertEqual(self.complete_post("token-a")[0], 200)
        self.assertEqual(self.gateway._active_requests, {})


class GlobalAdmissionTests(unittest.TestCase):
    def test_idle_connections_rejected_before_handler_spawn_and_health_is_bounded(self):
        class App:
            def health(self):
                return {"status": "ok"}
        server = make_server(App(), "token", "127.0.0.1", 0, max_connections=2)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        sockets = []
        try:
            with patch.object(server, "process_request_thread", wraps=server.process_request_thread) as handlers:
                thread.start()
                for _ in range(2):
                    sockets.append(socket.create_connection(server.server_address, timeout=2))
                self.assertTrue(wait_for(lambda: handlers.call_count == 2))
                extra = socket.create_connection(server.server_address, timeout=2)
                sockets.append(extra)
                # No request headers are sent: overload is handled before parsing.
                response = http.client.HTTPResponse(extra)
                response.begin()
                self.assertEqual(response.status, 503)
                self.assertIn(b"capacity", response.read())
                response.close()
                self.assertEqual(handlers.call_count, 2)
                for sock in sockets:
                    sock.close()
                self.assertTrue(wait_for(lambda: capacity_restored(server, 2)))
                health = socket.create_connection(server.server_address, timeout=2)
                sockets.append(health)
                health.sendall(b"GET /health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
                reply = http.client.HTTPResponse(health)
                reply.begin()
                self.assertEqual(reply.status, 200)
                reply.read()
                reply.close()
        finally:
            for sock in sockets:
                sock.close()
            server.shutdown()
            server.server_close()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertTrue(wait_for(lambda: capacity_restored(server, 2)))

    def test_thread_start_failure_returns_connection_slot_and_closes_socket(self):
        class Echo(BaseRequestHandler):
            def handle(self):
                self.request.sendall(b"accepted")
        http = Server(("127.0.0.1", 0), Echo, max_connections=1)
        client, accepted = socket.socketpair()
        second_client, second_accepted = socket.socketpair()
        try:
            with patch("runtime.common.threading.Thread.start", side_effect=RuntimeError("cannot start")):
                with self.assertRaises(RuntimeError):
                    http.process_request(accepted, ("fixture", 0))
            self.assertEqual(client.recv(1), b"")
            self.assertTrue(capacity_restored(http, 1))
            second_client.settimeout(2)
            http.process_request(second_accepted, ("fixture", 1))
            self.assertEqual(second_client.recv(20), b"accepted")
            self.assertTrue(wait_for(lambda: capacity_restored(http, 1)))
        finally:
            client.close()
            accepted.close()
            second_client.close()
            second_accepted.close()
            http.server_close()

    def test_invalid_limits_fail_closed(self):
        with self.assertRaises(ValueError):
            Server(("127.0.0.1", 0), BaseRequestHandler, max_connections=65)
        for limit in (0, -1, True, "4"):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                Gateway(lambda *_args, **_kwargs: {}, request_limit=limit)
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                Server(("127.0.0.1", 0), BaseRequestHandler, max_connections=limit)


if __name__ == "__main__":
    unittest.main()
