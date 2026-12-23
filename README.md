<h1 align="center">
  <img alt="Marrow" src="assets/marrow_logo.png" width="320">
</h1>

<p align="center"><strong>Standalone in-memory key-value server in Blood.</strong></p>

<p align="center"><code>RESP2</code> · <code>io_uring(7)</code> · <code>Binary AOF</code> · <code>Blood 0.0.19</code></p>

Marrow is a small standalone Redis-compatible server written in [Blood](https://blood-lang.org/), with optional binary AOF persistence and zero external runtime dependencies. It listens on `127.0.0.1:6380` by default.

```bash
blood run --release
```

## 📦 Getting started

You need Blood `0.0.19` (pinned in [package.blood](package.blood), a pre-alpha toolchain requiring Clang 16+) and a RESP2 client such as `redis-cli`. The `verify` dependency in [package.lock](package.lock) is test-only.

```bash
blood build --release --opt 3 --lto thin
./marrow
MARROW_ADDR=127.0.0.1:6380 MARROW_AOF=marrow.aof MARROW_AOF_SYNC=everysec ./marrow
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `MARROW_ADDR` | `127.0.0.1:6380` | Listen address |
| `MARROW_MAX_CLIENTS` | `1024` | Concurrent client cap |
| `MARROW_AOF` | disabled | AOF file path (without it, data is lost on exit) |
| `MARROW_AOF_SYNC` | `everysec` | Sync policy (`everysec`, `always`, or `no`) |
| `MARROW_AOF_AUTO_COMPACT` | `67108864` | Auto-compaction threshold in bytes (`0` disables it) |

## ⚡ Usage

```console
$ redis-cli -2 -h 127.0.0.1 -p 6380
127.0.0.1:6380> PING
PONG
127.0.0.1:6380> SET counter 41 EX 60
OK
127.0.0.1:6380> INCR counter
(integer) 42
127.0.0.1:6380> TTL counter
(integer) 60
127.0.0.1:6380> GET counter
"42"
127.0.0.1:6380> DEL counter
(integer) 1
```

| Command | Behavior |
| --- | --- |
| `PING [message]` | Return `PONG` or echo the given bulk string |
| `ECHO message` | Return the given bulk string unchanged |
| `SET key value [NX \| XX] [GET] [EX s \| PX ms \| KEEPTTL]` | Store value with optional existence check, old-value return, and expiry handling. Options are validated before writing |
| `GET key` | Return stored bytes or a null bulk string. Empty values stay distinct from missing keys |
| `MGET key [key ...]` | Return an array of values or nulls in argument order |
| `MSET key value [key value ...]` | Replace multiple keys in one request |
| `DEL / UNLINK key [key ...]` | Remove matching keys and return how many were actually removed |
| `EXISTS key [key ...]` | Count every matching argument, including duplicates |
| `INCR / DECR key` | Add or subtract `1` on a signed 64-bit decimal integer |
| `INCRBY / DECRBY key delta` | Add or subtract a signed 64-bit integer delta using Redis integer rules |
| `EXPIRE key seconds` | Set relative expiry in seconds, deleting immediately for nonpositive values |
| `PEXPIRE key milliseconds` | Set relative expiry in milliseconds, deleting immediately for nonpositive values |
| `PERSIST key` | Remove expiry from a live key and return `1`, or `0` otherwise |
| `TTL / PTTL key` | Return remaining seconds or milliseconds, `-1` for persistent keys, or `-2` when missing |
| `DBSIZE` | Return the number of stored keys |
| `FLUSHDB` | Delete all keys in the database |
| `BGREWRITEAOF` | Compact the AOF synchronously when persistence is enabled |
| `INFO [section]` | Return server, client, keyspace, and persistence counters |
| `SELECT 0` | Accept database `0` and reject other indices with `DB index is out of range` |
| `HELLO [2 [SETNAME name]]` | Negotiate RESP2 metadata and optional client name. RESP3 requests return `NOPROTO` |
| `CLIENT SETINFO\|SETNAME\|GETNAME\|ID` | Store or read connection metadata for standard client handshakes |

### Client compatibility

| Client | Tested version | Recommended config | Status | Notes |
| --- | --- | --- | --- | --- |
| redis-cli | 8.12.2 | `-2` | Pass | `-3` prints `NOPROTO` and falls back to RESP2. `-n 1` returns DB index out of range |
| redis-py | 8.2.1 | `protocol=2` | Pass | Default auto-falls back with a warning. Use `pipeline(transaction=False)`. `protocol=3` raises `NOPROTO` |
| go-redis | v9.24.1 | `Protocol 2` | Pass | Default and Protocol 3 fall back to RESP2. DB 1 returns DB index out of range |

Marrow accepts RESP2 bulk-string arrays only, with inline commands, RESP3, `CONFIG`, transactions, authentication, replication, and clustering outside the current scope.

Per-connection bounds apply before allocation (`64` arguments, `64 KiB` bulk string, `128 KiB` input and output buffers, `64 KiB` read chunk, `64` commands per turn, `16` accepts per tick).

## 🧬 Design

Seven source files ([main.blood](src/main.blood), [server.blood](src/server.blood), [uring.blood](src/uring.blood), [resp.blood](src/resp.blood), [commands.blood](src/commands.blood), [store.blood](src/store.blood), and [aof.blood](src/aof.blood)) run Linux `std.sys.Uring` (`io_uring` with multishot receives, provided buffers, batched sends, and batch AOF flushes) with automatic fallback to `std.sys.Poll`.

Requests pass through zero-copy `Span` parsing, a compact `Cmd` enum with `@cold` slow paths, and keyed `std.SecureMap` storage with compact `i64` expiry sentinels, bounded buffer reuse, and automatic shrinking after deletes.

Expiration combines lazy checks on lookup with bounded backward sweeps (`64` entries every `10 ms`). The optional CRC32C-checksummed binary AOF supports zero-copy `mmap_ro_fd` replay, atomic compaction, and clean `SIGINT` and `SIGTERM` flush on exit.

Blood `needs` declarations isolate clock, filesystem, environment, random, signal, network, and poll effects at the server boundary, while linear `std.os.Fd`, `Aof`, `ReadMap`, and `std.sys.Uring` handles enforce cleanup via `defer` and `errdefer`. `@budget(max_heap_allocs: 0)` checks zero heap allocations on hot commands.

## 📊 Performance

![Marrow throughput benchmark versus Redis 8.12.2](assets/benchmark_chart.png)

**Marrow beats Redis across every measured throughput workload** and cuts `p99` latency **by more than half** (pipeline 16).

At `100,000` keys Marrow uses `25.5 MiB` RSS versus `27.2 MiB` for Redis (`4.4 MiB` at startup versus `19.7 MiB` due to the `io_uring` buffer pool). At `1,000,000` unique keys it peaks at `207.5 MiB` versus `101.7 MiB` and drops to `79.1 MiB` after `DEL` (below Redis at `80.3` to `84.4 MiB`).

See [BENCHMARK.md](BENCHMARK.md) for latency percentiles, payload and concurrency scaling, AOF caveats, and reproduction steps.

## 🔬 Verification

Static and bounded checks include `blood check` (types, ownership, linear handles, and declared effects), two `verify.Model` tests in [commands_tests.blood](src/commands_tests.blood) exploring `22,621` command histories and `1,555` AOF replay histories (restarting across `SET`, `SET PX`, `PEXPIRE`, `PERSIST`, `DEL`, and clock steps), and `@budget(max_heap_allocs: 0)` across steady-state `PING`, `ECHO`, `GET`, `SET`, `INCR`, `DECR`, `TTL`, `PTTL`, and `EXISTS`.

`23` additional Blood unit, `std.sim`, `std.sys.MemFs`, and `std.sys.Signals.Test` tests cover byte-by-byte AOF truncation, zero-padded crash tails, corrupted record headers and checksums, exclusive AOF locking, atomic multi-key AOF replay, replay after `PERSIST` and extended `EXPIRE`, 2x auto-compaction growth, atomic compaction, table shrinking, and signal shutdown.

[scripts/check.py](scripts/check.py) checks `51` Redis differential replies, `HELLO 2`, `64 KiB` binary payloads, `16 KiB` pipelines, `SHUT_WR` half-close, extreme `PX` overflow handling, slow-consumer backpressure, `RLIMIT_NOFILE` recovery, `SIGKILL` crash and tail truncation, `SIGTERM` flush in `everysec` mode, `BGREWRITEAOF`, exclusive AOF locking, and `MARROW_ADDR`.

## 🧪 Development

```bash
blood check
blood lint --dead --entry marrow.main src/main.blood src/server.blood src/uring.blood src/resp.blood src/commands.blood src/store.blood src/aof.blood src/commands_tests.blood
blood test
python3 scripts/check.py
python3 scripts/bench.py
```

Both [scripts/check.py](scripts/check.py) and [scripts/bench.py](scripts/bench.py) manage disposable servers on loopback ports `6380` and `16380` and require `blood` (`0.0.19`) on `PATH`, Python 3, `redis-server`, and `redis-benchmark`.

Marrow 0.4.0 is an experimental Blood server for local development and disposable data. Contributions are welcome under [CONTRIBUTING.md](CONTRIBUTING.md) and the [MIT License](LICENSE).
