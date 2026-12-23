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
| `MARROW_MAX_MEMORY` | `0` | Memory cap in bytes or `K`/`M`/`G` (`KB`/`MB`/`GB`) suffixes (`0` disables it) |
| `MARROW_EVICTION` | `noeviction` | Eviction policy (`noeviction`, `allkeys-lru`, `volatile-lru`, or `volatile-ttl`) |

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
| `SET key value [NX \| XX] [GET] [EX s \| PX ms \| EXAT s \| PXAT ms \| KEEPTTL]` | Store value with optional existence check, old-value return, and expiry handling. Options are validated before writing |
| `SETNX key value` | Store a value only when the key does not exist |
| `GET key` | Return stored bytes or a null bulk string. Empty values stay distinct from missing keys |
| `GETDEL key` | Return a key's value and delete it in one step |
| `GETEX key [EX s \| PX ms \| EXAT s \| PXAT ms \| PERSIST]` | Return a key's value and update or clear its expiry |
| `STRLEN key` | Return the byte length of a stored value, or `0` when missing |
| `APPEND key value` | Append bytes to a key (or create it) and return the new length |
| `MGET key [key ...]` | Return an array of values or nulls in argument order |
| `MSET key value [key value ...]` | Replace multiple keys in one request |
| `MSETNX key value [key value ...]` | Store multiple keys only when none of them already exist |
| `DEL / UNLINK key [key ...]` | Remove matching keys and return how many were actually removed |
| `EXISTS key [key ...]` | Count every matching argument, including duplicates |
| `INCR / DECR key` | Add or subtract `1` on a signed 64-bit decimal integer |
| `INCRBY / DECRBY key delta` | Add or subtract a signed 64-bit integer delta using Redis integer rules |
| `EXPIRE key seconds` | Set relative expiry in seconds, deleting immediately for nonpositive values |
| `PEXPIRE key milliseconds` | Set relative expiry in milliseconds, deleting immediately for nonpositive values |
| `EXPIREAT / PEXPIREAT key timestamp` | Set an absolute Unix expiry in seconds or milliseconds, deleting past timestamps |
| `EXPIRETIME / PEXPIRETIME key` | Return the absolute Unix expiry in seconds or milliseconds, `-1`, or `-2` |
| `PERSIST key` | Remove expiry from a live key and return `1`, or `0` otherwise |
| `TTL / PTTL key` | Return remaining seconds or milliseconds, `-1` for persistent keys, or `-2` when missing |
| `SCAN cursor [MATCH pattern] [COUNT count]` | Incrementally iterate live keys with glob matching |
| `DBSIZE` | Return the number of stored keys |
| `FLUSHDB` | Delete all keys in the database |
| `BGREWRITEAOF` | Compact the AOF synchronously when persistence is enabled |
| `INFO [section]` | Return server, client, memory, keyspace, and persistence counters, filtered by optional section |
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

## 📊 Performance

![Marrow throughput benchmark versus Redis 8.12.2](assets/benchmark_chart.png)

**Marrow beats Redis across every pipelined throughput workload** and cuts `p99` latency **by more than half** (pipeline 16).

![Marrow memory benchmark versus Redis 8.12.2](assets/memory_chart.png)

**Marrow uses less memory than Redis at every measured key count** and immediately unmaps freed chunks back to `4.8 MiB` after `DEL` (versus `20.3 MiB` for Redis even after `MEMORY PURGE`).

See [BENCHMARK.md](BENCHMARK.md) for latency percentiles, payload and concurrency scaling, AOF caveats, and reproduction steps.

## 🧬 Design

Marrow runs Linux `io_uring(7)` (`std.sys.Uring` with multishot receives, provided buffers, batched sends, and batch AOF flushes) with automatic `std.sys.Poll` fallback. Requests go through zero-copy `Span` parsing into a keyed open-addressing store with 32-byte entries, a 256 KiB chunked byte pool, inline 64-bit integer counters, adaptive expiration sweeps (`64` to `256` entries every `10 ms`), optional sampled LRU or TTL eviction, and an optional CRC32C-checksummed binary AOF with `mmap` replay and atomic compaction.

Blood `needs` declarations keep clock, filesystem, network, random, signal, and poll effects at the server boundary, while linear `Fd`, `Aof`, `ReadMap`, and `Uring` handles enforce cleanup through `defer` and `errdefer`.

## 🔬 Verification

Static and bounded checks include `blood check` (types, ownership, linear handles, and declared effects), two `verify.Model` tests in [commands_tests.blood](src/commands_tests.blood) exploring `22,621` command histories and `1,555` AOF replay histories (restarting across `SET`, `SET PX`, `PEXPIRE`, `PERSIST`, `DEL`, and clock steps), and `@budget(max_heap_allocs: 0)` across steady-state `PING`, `ECHO`, `GET`, `SET`, `INCR`, `DECR`, `TTL`, `PTTL`, and `EXISTS`.

`30` additional Blood unit, `std.sim`, `std.sys.MemFs`, and `std.sys.Signals.Test` tests cover AOF truncation and corruption recovery, exclusive locking, `std.sim.sim_fs_cut_sweep` power-loss crash sweeps, BytePool reclamation, inline counters, maxmemory eviction, adaptive expiration sweeps, `SCAN` and string commands, and signal shutdown.

[scripts/check.py](scripts/check.py) checks `73` Redis differential replies alongside `HELLO 2`, `64 KiB` binary payloads, pipelining, `SHUT_WR` half-close, slow-consumer backpressure, `RLIMIT_NOFILE` recovery, `SIGKILL` and `SIGTERM` persistence handling, `BGREWRITEAOF`, exclusive AOF locking, maxmemory eviction, `SCAN`, filtered `INFO`, and `MARROW_ADDR`.

## 🧪 Development

```bash
blood check
blood lint --dead --entry marrow.main src/main.blood src/server.blood src/uring.blood src/resp.blood src/commands.blood src/store.blood src/aof.blood src/commands_tests.blood
blood test
python3 scripts/check.py
python3 scripts/bench.py
```

Both [scripts/check.py](scripts/check.py) and [scripts/bench.py](scripts/bench.py) manage disposable servers on loopback ports `6380` and `16380` and require `blood` (`0.0.19`) on `PATH`, Python 3, `redis-server`, and `redis-benchmark`.

Marrow 0.5.0 is an experimental Blood server for local development and disposable data. Contributions are welcome under [CONTRIBUTING.md](CONTRIBUTING.md) and the [MIT License](LICENSE).
