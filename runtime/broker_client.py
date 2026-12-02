"""Restricted SSH entrypoint. No server .env or provider credentials are read.

The existing client's first JSON message is split: only mount credentials go to
the root Unix broker; the HTTP bearer token remains here for gateway create/release.
"""
import argparse
import json
import os
import select
import signal
import socket
import sys
import threading
import time

from .common import Remote, request_json
from .remote_mount import emit
from .workspace_broker import MAX_LINE, SOCKET


def client_request(body):
    if (not isinstance(body, dict)
            or set(body) != {"port", "mode", "mount_token", "client_token"}
            or type(body["port"]) is not int or not 1024 <= body["port"] <= 65535
            or body["mode"] not in ("ro", "rw")):
        raise ValueError("Invalid client mount parameters")
    for key in ("mount_token", "client_token"):
        token = body[key]
        if (not isinstance(token, str) or not token or len(token) > 512
                or any(ord(c) < 33 or ord(c) > 126 for c in token)):
            raise ValueError("Invalid client credential")
    if len(body["mount_token"]) < 32:
        raise ValueError("Invalid mount credential")
    return {"op": "mount", "port": body["port"], "mode": body["mode"],
            "token": body["mount_token"]}


def first_message(fd, timeout=5):
    pending = b""
    deadline = time.monotonic() + timeout
    while b"\n" not in pending:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise RuntimeError("Client setup deadline exceeded")
        data = os.read(fd, 1024)
        if not data:
            raise RuntimeError("Client disconnected before setup")
        pending += data
        if len(pending) > MAX_LINE:
            raise ValueError("Client control message too large")
    line, pending = pending.split(b"\n", 1)
    return json.loads(line), pending


class BrokerChannel:
    def __init__(self, connection):
        self.connection, self.pending = connection, b""

    def send(self, value):
        self.connection.sendall(json.dumps(value).encode() + b"\n")

    def response(self, timeout):
        deadline = time.monotonic() + timeout
        while b"\n" not in self.pending:
            remaining = max(0, deadline - time.monotonic())
            if not select.select([self.connection], [], [], remaining)[0]:
                raise RuntimeError("Workspace broker response deadline exceeded")
            data = self.connection.recv(1024)
            if not data:
                raise RuntimeError("Workspace broker disconnected")
            self.pending += data
            if len(self.pending) > MAX_LINE:
                raise RuntimeError("Invalid workspace broker response")
        line, self.pending = self.pending.split(b"\n", 1)
        result = json.loads(line)
        if not isinstance(result, dict) or result.get("state") == "error":
            raise RuntimeError("Workspace broker rejected or lost mount")
        return result


def run(socket_path=SOCKET, *, stdin_fd=None, publish=emit, rpc_factory=Remote,
        health=request_json, stop=None):
    fd = sys.stdin.fileno() if stdin_fd is None else stdin_fd
    stop = stop if stop is not None else threading.Event()
    connection = channel = rpc = session_id = None
    failed = False
    try:
        body, pending = first_message(fd)
        request = client_request(body)
        connection = socket.socket(socket.AF_UNIX)
        connection.settimeout(5)
        connection.connect(socket_path)
        channel = BrokerChannel(connection)
        channel.send(request)  # Deliberately excludes client_token.
        event = channel.response(75)
        if (event.get("state") != "ready" or not isinstance(event.get("workspace"), str)
                or type(event.get("gateway_port")) is not int
                or not 1024 <= event["gateway_port"] <= 65535):
            raise RuntimeError("Invalid workspace broker readiness")
        from .mount_lease import lease_name
        workspace = event["workspace"]
        if lease_name(workspace) != workspace or not workspace.startswith("remote-"):
            raise RuntimeError("Broker returned an invalid workspace")
        gateway = f"http://127.0.0.1:{event['gateway_port']}"
        rpc = rpc_factory(gateway, body["client_token"], timeout=10)
        del body["client_token"], body["mount_token"], request
        if health(gateway + "/health", timeout=5).get("service") != "gateway":
            raise RuntimeError("Gateway health check failed")
        session_id = rpc("create", request_id=workspace, workspace=workspace,
                         mode=body["mode"])["session_id"]
        publish({"state": "ready", "session_id": session_id, "workspace": workspace,
                 "gateway_port": event["gateway_port"]})
        while not stop.is_set():
            if pending:
                if b"close\n" in pending or len(pending) > 4096:
                    break
            readable, _, _ = select.select([fd, connection], [], [], 0.5)
            if connection in readable:
                # Broker outputs nothing while healthy. EOF/error is terminal,
                # never interpreted as permission to re-create a session.
                raise RuntimeError("Workspace broker connection ended")
            if fd in readable:
                data = os.read(fd, 1024)
                if not data:
                    break
                pending += data
    except Exception:
        failed = True
        publish({"state": "error", "message": "Restricted workspace setup or transport failed"})
    finally:
        if channel is not None:
            try:
                channel.send({"op": "revoke"})
                if channel.response(5).get("state") != "revoked":
                    failed = True
            except Exception:
                failed = True
        if session_id is not None:
            try:
                rpc("release", session_id=session_id)
            except Exception:
                failed = True
        if channel is not None:
            try:
                channel.send({"op": "close"})
                event = channel.response(45)
                if event.get("state") != "closed" or event.get("clean") is not True:
                    failed = True
            except Exception:
                failed = True
        if connection is not None:
            connection.close()  # EOF revokes even if an earlier step failed.
        publish({"state": "closed"})
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", default=SOCKET)
    args = parser.parse_args()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.set())
    return run(args.socket, stop=stop)


if __name__ == "__main__":
    raise SystemExit(main())
