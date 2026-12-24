#!/usr/bin/env python3
# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""A stand-in companion device on loopback, speaking core.companion.channel's mutual TLS. (F8.3)

Usage: tls_companion_peer.py <cert.pem> <key.pem> <port-file> <log-file> [answer|error|silent]

It binds a port the OS hands out on 127.0.0.1 (never any other address) and writes the number
to <port-file> once it is listening. It presents <cert.pem> and demands a client certificate
that chains to the same <cert.pem>, so a test pins one self-signed identity at both ends, as
two paired devices pin each other's. Each connection is read once (one message, as
core.companion.executor sends one), the message is appended to <log-file> as one line BEFORE
the reply is sent, so a test that reads the log after a call returns sees exactly what arrived,
and the connection is closed after the reply.

The reply depends on the mode:
  answer  {"text":"companion-answer","tokens_used":5,"latency_ms":7}
  error   {"error":"model not loaded"}
  silent  nothing: the connection is closed unanswered
"""
import json
import os
import socket
import ssl
import sys

CERT, KEY, PORTFILE, LOG = sys.argv[1:5]
MODE = sys.argv[5] if len(sys.argv) > 5 else "answer"

REPLIES = {
    "answer": {"text": "companion-answer", "tokens_used": 5, "latency_ms": 7},
    "error": {"error": "model not loaded"},
}

ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.minimum_version = ssl.TLSVersion.TLSv1_2
ctx.load_cert_chain(CERT, KEY)
ctx.load_verify_locations(CERT)
ctx.verify_mode = ssl.CERT_REQUIRED

srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", 0))
srv.listen(4)
with open(PORTFILE + ".tmp", "w") as f:
    f.write(str(srv.getsockname()[1]))
os.replace(PORTFILE + ".tmp", PORTFILE)

while True:
    raw, _ = srv.accept()
    raw.settimeout(10)
    try:
        conn = ctx.wrap_socket(raw, server_side=True)
    except (ssl.SSLError, OSError) as e:
        with open(LOG, "a") as f:
            f.write("HANDSHAKE-FAILED %s\n" % type(e).__name__)
        raw.close()
        continue
    try:
        data = conn.recv(65536)
        with open(LOG, "a") as f:
            f.write(data.decode("utf-8", "replace").replace("\n", "\\n") + "\n")
        if MODE in REPLIES:
            conn.sendall(json.dumps(REPLIES[MODE], separators=(",", ":")).encode())
    except (ssl.SSLError, OSError) as e:
        with open(LOG, "a") as f:
            f.write("READ-FAILED %s\n" % type(e).__name__)
    finally:
        try:
            conn.close()
        except OSError:
            pass
