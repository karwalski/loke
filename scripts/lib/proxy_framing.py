#!/usr/bin/env python3
# Copyright 2026 loke contributors
# SPDX-License-Identifier: Apache-2.0
"""`loke proxy` against clients that stall, stop short or send too much. (F3.9f, F3.9g)

Usage: proxy_framing.py <loke-cli binary> <http_recorder.py> <work dir>

Starts the BUILT binary under a throwaway HOME whose config.toml names a recorder as Ollama, and
judges what a client is answered AND what the recorder received: a refused request must have sent
nothing, not even the NER layer's scan. It also reads the banner the proxy prints.
"""
import json
import os
import re
import socket
import subprocess
import sys
import time

BIN, RECORDER, WORK = sys.argv[1:4]
MAX = 1048576
ok = fail = 0


def check(cond, what):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("  FAIL %s" % what)
    return cond


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_for(cond, tries=80):
    for _ in range(tries):
        if cond():
            return True
        time.sleep(0.25)
    return False


def recorded():
    try:
        with open(log + ".bodies", encoding="utf-8") as f:
            return len(f.readlines())
    except FileNotFoundError:
        return 0


def connect(timeout=30):
    return socket.create_connection(("127.0.0.1", port), timeout=timeout)


def read_all(s):
    """Everything until the server closes; what arrived so far on a timeout or a reset."""
    got = b""
    try:
        while True:
            d = s.recv(65536)
            if not d:
                break
            got += d
    except OSError:
        pass
    return got.decode("utf-8", "replace")


def send(payload, half_close=False, timeout=30):
    s = connect(timeout)
    try:
        s.sendall(payload)
        if half_close:
            s.shutdown(socket.SHUT_WR)
    except OSError:
        pass
    got = read_all(s)
    s.close()
    return got


def request(body, headers=(), length=None):
    n = len(body) if length is None else length
    lines = ["POST /v1/messages HTTP/1.1", "Host: 127.0.0.1", "Connection: close"] + list(headers)
    if n >= 0:
        lines.append("Content-Length: %d" % n)
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + body


def status(answer):
    m = re.match(r"HTTP/1\.1 (\d{3}) ", answer)
    return int(m.group(1)) if m else 0


def refused(name, answer, want, before):
    check(status(answer) in want, "%s: answered %s (got %r)" % (name, "/".join(map(str, want)), answer[:120]))
    check(recorded() == before, "%s: nothing was scanned or sent (%d requests)" % (name, recorded() - before))


home = os.path.join(WORK, "home")
os.makedirs(os.path.join(home, ".loke"))
log = os.path.join(WORK, "rec.log")
portfile = os.path.join(WORK, "rec.port")
env = dict(os.environ, HOME=home)
procs = [subprocess.Popen([sys.executable, RECORDER, log, portfile, "harness"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, env=dict(env, RECORDER_MODELS="qwen2.5:7b,llama3:latest,gemma3:4b"))]
try:
    if not wait_for(lambda: os.path.exists(portfile) and open(portfile).read()):
        sys.exit("proxy_framing: the recorder never came up")
    with open(os.path.join(home, ".loke", "config.toml"), "w") as f:
        f.write('[providers]\nollama_url = "http://127.0.0.1:%s"\n\n[privacy]\npresidio_url = "http://127.0.0.1:%d"\n'
                % (open(portfile).read().strip(), free_port()))
    port = free_port()
    outpath = os.path.join(WORK, "proxy.out")
    proxy = subprocess.Popen([BIN, "proxy", "claude-code", "--port", str(port)], env=env,
                             stdout=open(outpath, "w"), stderr=subprocess.STDOUT)
    procs.append(proxy)

    def up():
        try:
            connect(0.5).close()
            return True
        except OSError:
            return False
    if not wait_for(up):
        sys.exit("proxy_framing: loke proxy never listened")

    good = json.dumps({"messages": [{"role": "user", "content": "Status of the harness record."}]}).encode()

    # The control: a whole request is forwarded and answered, so "nothing sent" below means something.
    before = recorded()
    a = send(request(good))
    check(status(a) == 200 and "Status of the harness record." in a, "control: a whole request is answered 200 (got %r)" % a[:160])
    check(recorded() > before, "control: and reached the model")
    head, _, reply = a.partition("\r\n\r\n")
    check("\r\nContent-Length: %d\r\n" % len(reply) in head + "\r\n", "control: with its length, not chunked (got %r)" % head)

    # One that arrives slowly, in pieces, is still whole.
    s = connect()
    raw = request(good)
    for i in range(0, len(raw), 60):
        s.sendall(raw[i:i + 60])
        time.sleep(0.05)
    a = read_all(s)
    check(status(a) == 200 and "Status of the harness record." in a, "pieces: a request in pieces is answered 200 (got %r)" % a[:160])

    # A large request under the bound: past one 4 KiB read, not cut.
    big = json.dumps({"prompt": "tail-marker " + "plain words " * 2000 + "end-marker"}).encode()
    a = send(request(big))
    check(status(a) == 200 and "end-marker" in a, "24 KB: answered whole (got %r)" % a[-120:])

    before = recorded()
    huge = json.dumps({"prompt": "x" * (MAX + 200000)}).encode()
    refused("over 1 MiB", send(request(huge)), (413,), before)
    refused("over 1 MiB, announced only", send(request(b"{", length=MAX + 1)), (413,), before)
    refused("a body with no Content-Length", send(request(good, length=-1)), (400, 411), before)
    refused("a body cut at a NUL octet", send(request(b'{"prompt":"a"}\x00' + b" " * 50)), (400,), before)
    refused("a Content-Length that is not a number", send(request(good, ["Content-Length: 5x"], length=-1)), (400,), before)

    # A client that stops half-way. No 200, nothing sent.
    a = send(request(good, length=len(good) + 40), half_close=True)
    check(status(a) != 200, "body cut by the client: not answered 200 (got %r)" % a[:120])
    check(recorded() == before, "body cut by the client: nothing was scanned or sent")

    # Stalled clients: one that says nothing, one mid-headers, one mid-body. Another client is
    # answered while they hold their connections, and each is let go.
    stalled = [connect(40) for _ in range(3)]
    stalled[1].sendall(b"POST /v1/messages HTTP/1.1\r\nHost: 127.0.0.1\r\n")
    stalled[2].sendall(request(good, length=len(good) + 40))
    time.sleep(0.5)
    t0 = time.time()
    a = send(request(good), timeout=8)
    check(status(a) == 200, "stalled clients: another is answered meanwhile (%.1fs, got %r)" % (time.time() - t0, a[:80]))
    before = recorded()
    for s, what in zip(stalled, ("silent", "mid-headers", "mid-body")):
        a = read_all(s)
        check(status(a) == 408 and time.time() - t0 < 30, "stalled client, %s: let go with 408 (%.1fs, got %r)" % (what, time.time() - t0, a[:80]))
    check(recorded() == before, "stalled clients: nothing of theirs was sent")

    # More of them than the proxy has workers: delayed by the bound, never blocked.
    stalled = [connect(60) for _ in range(6)]
    time.sleep(0.5)
    t0 = time.time()
    a = send(request(good), timeout=40)
    check(status(a) == 200, "six silent clients: another is still answered (%.1fs, got %r)" % (time.time() - t0, a[:80]))
    for s in stalled:
        s.close()

    # F3.9g. What the banner says is what runs. Read once the proxy has stopped, which is when its
    # buffered output reaches the file.
    proxy.terminate()
    proxy.wait(timeout=20)
    banner = open(outpath, encoding="utf-8").read()
    check("intercept" not in banner and "ANTHROPIC_BASE_URL" not in banner,
          "banner: does not promise to intercept a tool (%r)" % banner[:200])
    check("local model" in banner, "banner: says the prompt goes to the local model (%r)" % banner[:200])
finally:
    for p in reversed(procs):
        p.terminate()
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()

print("proxy framing: %d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
