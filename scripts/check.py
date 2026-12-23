"""Compare Marrow against Redis on fresh Linux loopback servers."""

import os
import resource
import select
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager


if not __debug__:
    raise RuntimeError("Run with Python assertions enabled")


def _wait_for_port(process, port):
    for _ in range(600):
        if process.poll() is not None:
            raise RuntimeError(f"Server on port {port} exited during startup")
        listener = subprocess.check_output(
            ["ss", "-Hltnp", "sport", "=", f":{port}"], text=True)
        if "pid=" in listener:
            pid = int(listener.split("pid=")[1].split(",")[0])
            if os.getpgid(pid) != process.pid:
                raise RuntimeError(f"Port {port} belongs to another process")
            return pid
        time.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for port {port}")


def _wait_for_pid_exit(pid, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.01)


def _clean_env(overrides=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("MARROW_")}
    if overrides:
        env.update(overrides)
    return env


@contextmanager
def server(redis, env=None, aof_args=None, port=None, binary=None):
    port = port or (16380 if redis else 6380)
    with tempfile.TemporaryDirectory() as directory:
        command = [binary] if (binary and not redis) else ["blood", "run", "--release"]
        if redis:
            command = [shutil.which("redis-server") or "/usr/sbin/redis-server",
                       "--bind", "127.0.0.1", "--port", str(port),
                       "--save", "", "--appendonly", "no", "--dir", directory]
            if aof_args:
                command.extend(aof_args)
        process = subprocess.Popen(
            command, start_new_session=True, stdout=subprocess.DEVNULL, env=_clean_env(env))
        pid = None
        try:
            pid = _wait_for_port(process, port)
            with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
                with sock.makefile("rb") as reader:
                    yield sock, reader, pid
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait()
            if pid is not None and pid != process.pid:
                _wait_for_pid_exit(pid)


def frame(*args):
    return b"*%d\r\n" % len(args) + b"".join(
        b"$%d\r\n" % len(arg) + arg + b"\r\n" for arg in args)


def admission(sock, reader, pid):
    # Force EMFILE on the server child only, then let the pending client in.
    limit = resource.prlimit(pid, resource.RLIMIT_NOFILE)
    with socket.socket() as waiting:
        waiting.settimeout(3)
        resource.prlimit(pid, resource.RLIMIT_NOFILE, (3, limit[1]))
        try:
            # Consume an already-prepared io_uring accept SQE whose nofile predates prlimit.
            with socket.create_connection(sock.getpeername(), timeout=3) as probe:
                probe.sendall(frame(b"PING"))
                if select.select([probe], [], [], 0.1)[0]:
                    with probe.makefile("rb") as stream:
                        assert reply(stream) == b"+PONG\r\n"
            waiting.connect(sock.getpeername())
            waiting.sendall(frame(b"PING"))
            assert not select.select([waiting], [], [], 0.25)[0]
            sock.sendall(frame(b"GET", b"alive"))
            assert reply(reader) == b"$1\r\n1\r\n"
        finally:
            resource.prlimit(pid, resource.RLIMIT_NOFILE, limit)
        with waiting.makefile("rb") as stream:
            assert reply(stream) == b"+PONG\r\n"


def reply(reader):
    line = reader.readline()
    assert line.endswith(b"\r\n")
    if line.startswith(b"$") and line != b"$-1\r\n":
        size = int(line[1:])
        body = reader.read(size + 2)
        assert len(body) == size + 2 and body.endswith(b"\r\n")
        return line + body
    if line.startswith(b"*"):
        count = int(line[1:])
        return line + b"".join(reply(reader) for _ in range(count))
    return line


def check_marrow(sock, reader):
    def read_item():
        line = reader.readline()
        assert line.endswith(b"\r\n")
        if line.startswith(b"$") and line != b"$-1\r\n":
            size = int(line[1:])
            body = reader.read(size + 2)
            assert len(body) == size + 2 and body.endswith(b"\r\n")
            return body[:-2]
        if line.startswith(b":"):
            return int(line[1:])
        if line == b"*0\r\n":
            return []
        raise AssertionError(f"unexpected item: {line!r}")

    sock.sendall(frame(b"HELLO", b"2", b"SETNAME", b"app"))
    assert reader.readline() == b"*14\r\n"
    items = [read_item() for _ in range(14)]
    info = dict(zip(items[::2], items[1::2], strict=True))
    assert info[b"server"] == b"marrow", info
    assert info[b"version"] == b"0.5.0", info
    assert info[b"proto"] == 2, info
    assert info[b"mode"] == b"standalone", info
    assert info[b"role"] == b"master", info
    assert info[b"modules"] == [], info
    session_id = info[b"id"]
    assert isinstance(session_id, int), info

    sock.sendall(frame(b"CLIENT", b"GETNAME"))
    assert reply(reader) == b"$3\r\napp\r\n"
    sock.sendall(frame(b"CLIENT", b"ID"))
    assert reply(reader) == b":%d\r\n" % session_id

    sock.sendall(frame(b"HELLO", b"3"))
    assert reply(reader) == b"-NOPROTO unsupported protocol version\r\n"
    sock.sendall(frame(b"SELECT", b"1"))
    assert reply(reader) == b"-ERR DB index is out of range\r\n"

    sock.sendall(frame(b"SET", b"ovf", b"1", b"PX", b"9223372036854775000"))
    assert reply(reader).startswith(b"-ERR invalid expire time")
    sock.sendall(frame(b"PING"))
    assert reply(reader) == b"+PONG\r\n"

    payload = b"\x00\xffa\r" * 16384
    with socket.create_connection(sock.getpeername(), timeout=3) as writer:
        writer.sendall(frame(b"SET", b"big64k", payload))
        with writer.makefile("rb") as stream:
            assert reply(stream) == b"+OK\r\n"
    sock.sendall(frame(b"GET", b"big64k"))
    assert reply(reader) == b"$65536\r\n" + payload + b"\r\n"
    sock.sendall(frame(b"MGET", b"big64k"))
    assert reply(reader) == b"*1\r\n$65536\r\n" + payload + b"\r\n"
    sock.sendall(frame(b"MGET", b"big64k", b"big64k"))
    assert reply(reader) == b"-ERR reply exceeds limit\r\n"

    slow = socket.create_connection(sock.getpeername(), timeout=3)
    slow.sendall(frame(b"GET", b"big64k") * 8)
    sock.sendall(frame(b"PING"))
    assert reply(reader) == b"+PONG\r\n"
    slow.close()
    time.sleep(0.05)

    oversized = socket.create_connection(sock.getpeername(), timeout=3)
    try:
        oversized.sendall(b"*1\r\n$65536\r\n" + b"a" * 200000)
        oversized.settimeout(2)
        # Server must close the connection without blocking the main client.
        try:
            assert oversized.recv(64) == b""
        except ConnectionResetError:
            pass
    finally:
        oversized.close()
    sock.sendall(frame(b"PING"))
    assert reply(reader) == b"+PONG\r\n"

    sock.sendall(frame(b"DEL", b"big64k"))
    assert reply(reader) == b":1\r\n"

    p16k = b"\x01\xfe" * 8192
    keys16 = [b"p16k:%d" % i for i in range(16)]
    with socket.create_connection(sock.getpeername(), timeout=3) as pipe:
        pipe.sendall(b"".join(frame(b"SET", k, p16k) for k in keys16))
        with pipe.makefile("rb") as stream:
            for _ in range(16):
                assert reply(stream) == b"+OK\r\n"
    sock.sendall(frame(b"GET", keys16[-1]))
    assert reply(reader) == b"$16384\r\n" + p16k + b"\r\n"
    sock.sendall(frame(b"DEL", *keys16))
    assert reply(reader) == b":16\r\n"

    with socket.create_connection(sock.getpeername(), timeout=3) as hc:
        hc.sendall(frame(b"INCR", b"halfclose") * 65)
        hc.shutdown(socket.SHUT_WR)
        with hc.makefile("rb") as stream:
            for i in range(1, 66):
                assert reply(stream) == b":%d\r\n" % i
            assert stream.read(64) == b""
    sock.sendall(frame(b"DEL", b"halfclose"))
    assert reply(reader) == b":1\r\n"

    scan_keys = [b"scan:a", b"scan:b", b"scan:c", b"other:1"]
    for k in scan_keys:
        sock.sendall(frame(b"SET", k, b"1"))
        assert reply(reader) == b"+OK\r\n"
    cursor = b"0"
    found = set()
    for _ in range(100):
        sock.sendall(frame(b"SCAN", cursor, b"MATCH", b"scan:*", b"COUNT", b"2"))
        assert reader.readline() == b"*2\r\n"
        cursor = read_item()
        arr_header = reader.readline()
        assert arr_header.startswith(b"*") and arr_header.endswith(b"\r\n")
        count = int(arr_header[1:])
        for _ in range(count):
            found.add(read_item())
        if cursor == b"0":
            break
    assert cursor == b"0"
    assert found == {b"scan:a", b"scan:b", b"scan:c"}, found
    sock.sendall(frame(b"DEL", *scan_keys))
    assert reply(reader) == b":4\r\n"

    sock.sendall(frame(b"INFO", b"server"))
    info_server = reply(reader)
    assert b"# Server" in info_server and b"# Memory" not in info_server
    sock.sendall(frame(b"INFO", b"memory"))
    info_memory = reply(reader)
    assert b"# Memory" in info_memory and b"# Server" not in info_memory
    sock.sendall(frame(b"INFO", b"persistence"))
    info_persistence = reply(reader)
    assert b"# Persistence" in info_persistence and b"# Clients" not in info_persistence


def trace(redis, key):
    with server(redis) as (sock, reader, pid):
        with socket.create_connection(sock.getpeername(), timeout=3) as writer:
            writer.sendall(frame(b"SET", key, b"\x00\xff\r\n"))
            with writer.makefile("rb") as stream:
                assert reply(stream) == b"+OK\r\n"
        commands = [
            (b"PING",), (b"PING", b"hi"), (b"ECHO", b"\x00hi"),
            (b"SELECT", b"0"), (b"CLIENT", b"SETNAME", b"app"),
            (b"CLIENT", b"GETNAME"), (b"CLIENT", b"SETNAME", b""),
            (b"CLIENT", b"GETNAME"), (b"CLIENT", b"SETINFO", b"LIB-NAME", b"check"),
            (b"CLIENT", b"SETINFO", b"LIB-VER", b"0.2"),
            (b"CLIENT", b"SETINFO", b"BAD", b"val"),
            (b"CLIENT", b"NOPE"), (b"HELLO", b"4"),
            (b"GET", key), (b"SET", key, b""), (b"GET", key),
            (b"SET", key, b"9223372036854775807", b"EX", b"600"),
            (b"INCR", key), (b"GET", key), (b"TTL", key),
            (b"SET", key, b"3"), (b"TTL", key), (b"EXISTS", key, key),
            (b"DEL", key, key), (b"GET", key), (b"DECR", key),
            (b"DECRBY", key, b"1"),
            (b"EXPIRE", key, b"300"), (b"INCRBY", key, b"-2"),
            (b"INCRBY", key, b"01"), (b"GET", key), (b"TTL", key),
            (b"SET", key, b"1", b"PX", b"0"), (b"GET", key),
            (b"EXPIRE", key, b"0"), (b"TTL", key),
            (b"SET", key, b"first", b"NX"),
            (b"SET", key, b"second", b"NX"),
            (b"SET", key, b"third", b"XX", b"GET"),
            (b"SET", key, b"fourth", b"EX", b"300"),
            (b"SET", key, b"fifth", b"KEEPTTL"),
            (b"PERSIST", key), (b"TTL", key),
            (b"PEXPIRE", key, b"0"), (b"PTTL", key),
            (b"MSET", key, b"a", b"m2", b"b"),
            (b"MGET", key, b"m2", b"missing"),
            (b"UNLINK", key, b"m2"),
            (b"DBSIZE",),
            (b"SET", b"ext", b"hello"), (b"STRLEN", b"ext"), (b"APPEND", b"ext", b"!"), (b"GET", b"ext"),
            (b"SETNX", b"ext", b"no"), (b"SETNX", b"nx1", b"yes"), (b"GET", b"nx1"),
            (b"MSETNX", b"nx1", b"no", b"nx2", b"no"), (b"MSETNX", b"nx2", b"ok", b"nx3", b"ok"), (b"MGET", b"nx2", b"nx3"),
            (b"GETEX", b"ext", b"EX", b"300"), (b"EXPIREAT", b"ext", b"2000000000"), (b"EXPIRETIME", b"ext"),
            (b"PEXPIREAT", b"ext", b"2000000000500"), (b"PEXPIRETIME", b"ext"), (b"EXPIRETIME", b"ext"),
            (b"GETEX", b"ext", b"PERSIST"), (b"EXPIRETIME", b"ext"),
            (b"GETDEL", b"ext"), (b"GETDEL", b"ext"), (b"STRLEN", b"ext"),
            (b"INFO", b"nosuchsection"),
            (b"FLUSHDB",),
            (b"DBSIZE",),
        ]
        sock.sendall(b"".join(frame(*args) for args in commands))
        replies = [reply(reader) for _ in commands]
        if not redis:
            sock.sendall(frame(b"SET", b"alive", b"1"))
            assert reply(reader) == b"+OK\r\n"
            check_marrow(sock, reader)
            admission(sock, reader, pid)
        return replies


def check_aof():
    with tempfile.TemporaryDirectory() as directory:
        aof_path = os.path.join(directory, "marrow.aof")
        env = _clean_env({"MARROW_AOF": aof_path, "MARROW_AOF_SYNC": "always"})

        def start(proc_env=env):
            return subprocess.Popen(
                ["blood", "run", "--release"],
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                env=proc_env,
            )

        def stop(process, sig=signal.SIGTERM, srv_pid=None):
            if process.poll() is None:
                os.killpg(process.pid, sig)
                process.wait()
            if srv_pid is not None and srv_pid != process.pid:
                _wait_for_pid_exit(srv_pid)

        process = start()
        srv_pid = None
        try:
            srv_pid = _wait_for_port(process, 6380)
            with socket.create_connection(("127.0.0.1", 6380), timeout=10) as sock:
                with sock.makefile("rb") as reader:
                    writes = [
                        ((b"SET", b"bin\x00", b"\x00\xff\r\n"), b"+OK\r\n"),
                        ((b"SET", b"cnt", b"10", b"EX", b"60"), b"+OK\r\n"),
                        ((b"INCR", b"cnt"), b":11\r\n"),
                        ((b"SET", b"short", b"gone", b"PX", b"150"), b"+OK\r\n"),
                        ((b"SET", b"pa", b"v", b"PX", b"150"), b"+OK\r\n"),
                        ((b"SET", b"pb", b"v", b"PX", b"150"), b"+OK\r\n"),
                        ((b"PERSIST", b"pa"), b":1\r\n"),
                        ((b"EXPIRE", b"pb", b"60"), b":1\r\n"),
                        ((b"SET", b"delme", b"x"), b"+OK\r\n"),
                        ((b"DEL", b"delme"), b":1\r\n"),
                        ((b"SET", b"tail", b"dropme"), b"+OK\r\n"),
                    ]
                    for args, expected in writes:
                        sock.sendall(frame(*args))
                        assert reply(reader) == expected
            time.sleep(0.25)
            stop(process, signal.SIGKILL, srv_pid)
        finally:
            stop(process, signal.SIGKILL, srv_pid)

        size = os.path.getsize(aof_path)
        assert size > 5
        with open(aof_path, "r+b") as aof_file:
            aof_file.truncate(size - 5)

        process = start()
        srv_pid = None
        try:
            srv_pid = _wait_for_port(process, 6380)
            with socket.create_connection(("127.0.0.1", 6380), timeout=10) as sock:
                with sock.makefile("rb") as reader:
                    sock.sendall(frame(b"GET", b"bin\x00"))
                    assert reply(reader) == b"$4\r\n\x00\xff\r\n\r\n"
                    sock.sendall(frame(b"GET", b"cnt"))
                    assert reply(reader) == b"$2\r\n11\r\n"
                    sock.sendall(frame(b"TTL", b"cnt"))
                    ttl_reply = reply(reader)
                    assert ttl_reply.startswith(b":")
                    ttl = int(ttl_reply[1:])
                    assert 0 < ttl <= 60, ttl
                    sock.sendall(frame(b"GET", b"short"))
                    assert reply(reader) == b"$-1\r\n"
                    sock.sendall(frame(b"MGET", b"pa", b"pb"))
                    assert reply(reader) == b"*2\r\n$1\r\nv\r\n$1\r\nv\r\n"
                    sock.sendall(frame(b"GET", b"delme"))
                    assert reply(reader) == b"$-1\r\n"
                    sock.sendall(frame(b"GET", b"tail"))
                    assert reply(reader) == b"$-1\r\n"
                    sock.sendall(frame(b"SET", b"after", b"ok"))
                    assert reply(reader) == b"+OK\r\n"
            stop(process, signal.SIGTERM, srv_pid)
        finally:
            stop(process, signal.SIGTERM, srv_pid)

        process = start()
        srv_pid = None
        try:
            srv_pid = _wait_for_port(process, 6380)
            with socket.create_connection(("127.0.0.1", 6380), timeout=10) as sock:
                with sock.makefile("rb") as reader:
                    sock.sendall(frame(b"GET", b"after"))
                    assert reply(reader) == b"$2\r\nok\r\n"
        finally:
            stop(process, signal.SIGTERM, srv_pid)

        everysec_path = os.path.join(directory, "everysec.aof")
        everysec_env = _clean_env({"MARROW_AOF": everysec_path, "MARROW_AOF_SYNC": "everysec"})
        process = start(everysec_env)
        srv_pid = None
        try:
            srv_pid = _wait_for_port(process, 6380)
            with socket.create_connection(("127.0.0.1", 6380), timeout=10) as sock:
                with sock.makefile("rb") as reader:
                    sock.sendall(frame(b"SET", b"sigterm", b"ok"))
                    assert reply(reader) == b"+OK\r\n"
            os.kill(srv_pid, signal.SIGTERM)
            assert process.wait() == 0
        finally:
            stop(process, signal.SIGTERM, srv_pid)

        def assert_aof_locked(path, sock, reader):
            dup = start(_clean_env({
                "MARROW_ADDR": "127.0.0.1:6381",
                "MARROW_AOF": path,
                "MARROW_AOF_SYNC": "always",
            }))
            try:
                assert dup.wait(timeout=5) != 0
            finally:
                stop(dup, signal.SIGTERM)
            sock.sendall(frame(b"PING"))
            assert reply(reader) == b"+PONG\r\n"

        compact_val = b"c" * 1024
        with server(False, env={"MARROW_AOF": everysec_path, "MARROW_AOF_SYNC": "everysec"}) as (sock, reader, _):
            sock.sendall(frame(b"GET", b"sigterm"))
            assert reply(reader) == b"$2\r\nok\r\n"
            assert_aof_locked(everysec_path, sock, reader)
            for _ in range(200):
                sock.sendall(frame(b"SET", b"compact_key", compact_val))
                assert reply(reader) == b"+OK\r\n"
            before = os.path.getsize(everysec_path)
            os.chmod(everysec_path, 0o600)
            decoy = f"{everysec_path}.tmp"
            with open(decoy, "wb") as f:
                f.write(b"keep-me")
            sock.sendall(frame(b"BGREWRITEAOF"))
            assert reply(reader) == b"+OK\r\n"
            after = os.path.getsize(everysec_path)
            assert after < before // 10, (before, after)
            assert (os.stat(everysec_path).st_mode & 0o777) == 0o600
            with open(decoy, "rb") as f:
                assert f.read() == b"keep-me"
            assert_aof_locked(everysec_path, sock, reader)

        with server(False, env={"MARROW_AOF": everysec_path, "MARROW_AOF_SYNC": "everysec"}) as (sock, reader, _):
            sock.sendall(frame(b"GET", b"compact_key"))
            assert reply(reader) == b"$1024\r\n" + compact_val + b"\r\n"

        with server(False, env={"MARROW_ADDR": "127.0.0.1:6381"}, port=6381) as (sock, reader, _):
            sock.sendall(frame(b"PING"))
            assert reply(reader) == b"+PONG\r\n"

        process = start(_clean_env())
        srv_pid = None
        stalled = None
        try:
            srv_pid = _wait_for_port(process, 6380)
            stalled = socket.create_connection(("127.0.0.1", 6380), timeout=3)
            stalled.sendall(frame(b"SET", b"big64k", b"z" * 65536))
            assert stalled.recv(5) == b"+OK\r\n"
            stalled.settimeout(0.5)
            try:
                stalled.sendall(frame(b"GET", b"big64k") * 200)
            except (OSError, TimeoutError):
                pass
            time.sleep(0.1)
            os.kill(srv_pid, signal.SIGTERM)
            assert process.wait(timeout=2) == 0
        finally:
            if stalled is not None:
                stalled.close()
            stop(process, signal.SIGTERM, srv_pid)


def check_memory():
    val = b"m" * 200
    with server(False, env={"MARROW_MAX_MEMORY": "2048", "MARROW_EVICTION": "noeviction"}) as (sock, reader, _):
        stored = 0
        hit_oom = False
        for i in range(30):
            sock.sendall(frame(b"SET", b"mem:%d" % i, val))
            res = reply(reader)
            if res == b"-OOM command not allowed when used memory > 'maxmemory'\r\n":
                hit_oom = True
                break
            assert res == b"+OK\r\n", res
            stored += 1
        assert hit_oom and stored >= 1, (hit_oom, stored)

        sock.sendall(frame(b"INFO"))
        info_reply = reply(reader)
        assert b"maxmemory:2048\r\n" in info_reply
        assert b"maxmemory_policy:noeviction\r\n" in info_reply
        assert b"used_memory:" in info_reply

        sock.sendall(frame(b"DEL", b"mem:0"))
        assert reply(reader) == b":1\r\n"
        sock.sendall(frame(b"SET", b"mem:after", val))
        assert reply(reader) == b"+OK\r\n"

    with tempfile.TemporaryDirectory() as directory:
        mem_aof = os.path.join(directory, "mem.aof")
        env = {"MARROW_MAX_MEMORY": "2048", "MARROW_EVICTION": "allkeys-lru",
               "MARROW_AOF": mem_aof, "MARROW_AOF_SYNC": "always"}
        with server(False, env=env) as (sock, reader, _):
            for i in range(30):
                sock.sendall(frame(b"SET", b"lru:%d" % i, val))
                assert reply(reader) == b"+OK\r\n"

            sock.sendall(frame(b"INFO"))
            info_reply = reply(reader)
            evicted = None
            for line in info_reply.splitlines():
                if line.startswith(b"evicted_keys:"):
                    evicted = int(line.split(b":", 1)[1])
                    break
            assert evicted is not None and evicted > 0, evicted

            missing = []
            for i in range(30):
                sock.sendall(frame(b"GET", b"lru:%d" % i))
                if reply(reader) == b"$-1\r\n":
                    missing.append(i)
            assert len(missing) >= 1
            assert 29 not in missing

        with server(False, env={"MARROW_AOF": mem_aof, "MARROW_AOF_SYNC": "always"}) as (sock, reader, _):
            for i in missing:
                sock.sendall(frame(b"GET", b"lru:%d" % i))
                assert reply(reader) == b"$-1\r\n", i
            sock.sendall(frame(b"GET", b"lru:29"))
            assert reply(reader) == b"$200\r\n" + val + b"\r\n"


if __name__ == "__main__":
    key = os.urandom(8) + b"\x00\xff"
    reference = trace(True, key)
    actual = trace(False, key)
    for i, (expected, observed) in enumerate(zip(reference, actual, strict=True)):
        assert expected == observed, (i, expected, observed)
    check_aof()
    check_memory()
    print(f"{len(actual)} replies matched Redis, 64 KiB binary, slow consumer, FD recovery, AOF crash/compaction, SIGTERM flush, MARROW_ADDR, and maxmemory/eviction passed")
