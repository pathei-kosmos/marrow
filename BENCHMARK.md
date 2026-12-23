# Loopback baseline

All measurements ran with `Blood 0.0.19`, `Redis 8.12.2`, `redis-benchmark 8.12.2`, and `Python 3.13.18` on a single x86_64 Linux host with six CPUs. One server ran at a time on loopback with persistence off except in the append-only log section.

Marrow uses Blood's `std.sys.Uring` (`io_uring` on Linux with multishot receives, provided buffers, batched sends, bounded active completion harvest of up to `32` nonblocking polls, and batch AOF group commit) with automatic `std.sys.Poll` fallback. `scripts/bench.py` compiles Marrow once with `blood build marrow.main --release --opt 3 --lto thin` before running measurements.

Marrow beat Redis `8.12.2` on every measured throughput workload, from pipeline `1` (`1.4%` to `2.2%` faster) and pipeline `16` (`20%` to `46%` faster) through `16 KiB` writes (`61%` faster), `1,000,000` unique inserts (`18%` faster), and `everysec` AOF (`2.0x` faster). At pipeline `16`, `p99` latency drops from `0.239` to `0.279 ms` for Redis to `0.103` to `0.107 ms` for Marrow. Idle CPU with no traffic measures `0.0%`, while bounded active polling trades extra CPU during light single-client traffic (`99.5%` versus `56.0%` at `1 / 1`) for lower latency (`0.015 ms` versus `0.023 ms` `p50`).

## Sustained workloads

Each run used `16` clients and `10,000` 32-byte keys with warmup `100,000 * depth`, measuring `1.28M` requests at depth `1` and `16M` at depth `16` (`9.7` to `14.2 s` per run). Values show the mean of two reversed-order runs.

### Throughput and CPU

| Command | Pipeline | Marrow kreq/s | Redis kreq/s | Marrow CPU | Redis CPU |
| --- | --- | --- | --- | --- | --- |
| GET | 1 | 112.2 | 109.7 | 99.3% | 95.6% |
| SET | 1 | 112.0 | 110.5 | 98.2% | 97.3% |
| INCR | 1 | 112.6 | 111.0 | 99.4% | 96.8% |
| GET | 16 | 1643.4 | 1369.0 | 99.9% | 100.0% |
| SET | 16 | 1643.7 | 1129.8 | 99.8% | 99.8% |
| INCR | 16 | 1647.8 | 1310.9 | 99.8% | 100.0% |

### Tail latency

| Command | Pipeline | Marrow p99 ms | Redis p99 ms | Marrow p99.9 ms | Redis p99.9 ms |
| --- | --- | --- | --- | --- | --- |
| GET | 1 | 0.103 | 0.103 | 0.119 | 0.139 |
| SET | 1 | 0.099 | 0.103 | 0.119 | 0.119 |
| INCR | 1 | 0.095 | 0.103 | 0.115 | 0.119 |
| GET | 16 | 0.103 | 0.239 | 0.119 | 0.263 |
| SET | 16 | 0.107 | 0.279 | 0.119 | 0.347 |
| INCR | 16 | 0.107 | 0.247 | 0.123 | 0.275 |

Median `p50` latency was `0.079 ms` at depth `1` for both servers, and `0.087 ms` for Marrow versus `0.159` to `0.199 ms` for Redis at depth `16`.

## Payload scaling

Each run used `16` clients, pipeline `16`, and `10,000` keys across `8M` requests at `256 B`, `2M` at `4 KiB`, and `500k` at `16 KiB`.

| Workload | Marrow kreq/s | Redis kreq/s | Marrow p99 ms | Redis p99 ms | RSS MiB (Marrow / Redis) |
| --- | --- | --- | --- | --- | --- |
| GET 256 B | 1568.0 | 1311.3 | 0.119 | 0.239 | 8.4 / 23.0 |
| SET 256 B | 1563.7 | 1166.7 | 0.111 | 0.271 | 8.4 / 22.8 |
| GET 4 KiB | 709.7 | 670.2 | 0.135 | 0.423 | 46.0 / 69.4 |
| SET 4 KiB | 707.5 | 375.3 | 0.279 | 0.247 | 46.0 / 68.8 |
| GET 16 KiB | 264.3 | 209.4 | 0.439 | 0.439 | 163.3 / 215.2 |
| SET 16 KiB | 264.3 | 163.9 | 0.807 | 0.439 | 166.3 / 217.0 |

Tail `p99.9` ranged from `0.135` to `0.943 ms` for Marrow versus `0.263` to `0.495 ms` for Redis.

## Concurrency scaling

Each run issued `GET` over `10,000` 32-byte keys with `400k` requests at `1 / 1`, `1M` at `64 / 1`, and `16M` at `64 / 16`.

| Clients / Pipeline | Marrow kreq/s | Redis kreq/s | Marrow p99 ms | Redis p99 ms | CPU (Marrow / Redis) |
| --- | --- | --- | --- | --- | --- |
| 1 / 1 | 58.8 | 40.7 | 0.023 | 0.031 | 99.5% / 56.0% |
| 64 / 1 | 110.7 | 109.4 | 0.375 | 0.327 | 93.0% / 95.4% |
| 64 / 16 | 1617.6 | 1404.1 | 0.375 | 0.903 | 98.5% / 100.0% |

## Memory scaling

Each run inserted `1,000,000` unique sequential 32-byte `SET`s, verified them with pipelined `GET` and `DEL` in batches of `100`, and waited `1 s` before the final sample. RSS measures resident process memory from `/proc/PID/smaps_rollup` rather than stored payload bytes.

Marrow inserted at `41.9` and `41.0 kreq/s` (mean `41.5 kreq/s`) with `p50` `0.022 ms`, `p99` `0.032` to `0.035 ms`, and `88.4%` to `90.0%` CPU versus `35.4` and `34.8 kreq/s` (mean `35.1 kreq/s`), `p50` `0.024` to `0.025 ms`, `p99` `0.037` to `0.038 ms`, and `49.2%` to `50.2%` CPU for Redis.

| Server | Empty | 10k keys | 100k keys | 1M keys | After DEL |
| --- | --- | --- | --- | --- | --- |
| Marrow | 4.4 MiB | 6.6 MiB | 25.5 MiB | 207.5 MiB | 79.1 MiB |
| Redis | 19.7 MiB | 20.4 MiB | 27.2 MiB | 101.7 MiB | 82.3 MiB |

Values show the mean of two runs. The `io_uring` provided-buffer ring accounts for roughly `2.2 MiB` of the `4.4 MiB` startup RSS, and post-`DEL` RSS stays at `81,016` to `81,032 KiB` (`79.1 MiB`), below Redis (`82,180` to `86,452 KiB`).

## Append-only log

Each run issued 32-byte `SET` commands from `16` clients at pipeline `16`, writing to a fresh `tmpfs`-backed temporary directory per run.

| Sync policy | Requests | Marrow kreq/s | Redis kreq/s | Marrow p99 ms | Redis p99 ms |
| --- | --- | --- | --- | --- | --- |
| everysec | 16,000,000 | 1616.0 | 801.5 | 0.103 | 0.391 |
| always | 50,000 | 1612.9 | 769.2 | 0.135 | 0.463 |

The `always` run lasted only `0.034` and `0.067` seconds on `tmpfs` (RAM), so those numbers reflect group-committed software overhead in memory rather than physical disk `fsync` latency where hardware sync dominates and throughput sits much closer to Redis.

## Verification scope

Blood static checks cover types, ownership, linear `Fd`, `Aof`, `ReadMap`, and `Uring` handles, and declared `needs` and `fails` effects. `verify.Model` exhaustively checked `22,621` command histories up to length `4` over two keys, three clock positions, and representative values for `SET`, `SET PX`, `INCR`, `DEL`, `GET`, `EXISTS`, and `TTL`, plus `1,555` AOF replay histories restarting across `SET`, `SET PX`, `PEXPIRE`, `PERSIST`, `DEL`, and clock steps. The `@budget(max_heap_allocs: 0)` test proves zero heap allocations across steady-state `PING`, `ECHO`, `GET` (hit and miss), `SET`, `INCR`, `DECR`, `TTL`, `PTTL`, and `EXISTS`.

Experimental checks include `23` other Blood unit, `std.sim`, `std.sys.MemFs`, and `std.sys.Signals.Test` tests covering byte-by-byte AOF truncation, zero-padded crash tails, corrupted record headers and checksums, exclusive AOF locking, atomic multi-key AOF replay, replay after `PERSIST` and extended `EXPIRE`, `2x` auto-compaction growth, atomic compaction, table shrinking, and signal shutdown. `scripts/check.py` matched `51` replies against Redis `8.12.2` and tested `HELLO 2`, `64 KiB` binary payloads, extreme `PX` overflow handling, `MGET` limit enforcement, oversized incomplete input rejection, `16 KiB` pipelined `SET`s, `SHUT_WR` half-close, slow-consumer disconnect, live `RLIMIT_NOFILE` recovery, `SIGKILL` crash and tail truncation, `PERSIST` and extended `EXPIRE` recovery, stalled-client `SIGTERM` shutdown, `SIGTERM` flush in `everysec` mode, `BGREWRITEAOF` compaction, exclusive AOF locking, and `MARROW_ADDR`.

## Reproduce

Put `blood` (`0.0.19`) on `PATH` and run the commands below against fresh disposable servers on loopback ports `6380` and `16380`. `scripts/bench.py` compiles Marrow once with `blood build marrow.main --release --opt 3 --lto thin` before running measurements. Ignore the harmless `CONFIG` warning printed by `redis-benchmark`.

```bash
export PATH="$HOME/.blood/bin:$PATH"
blood check
blood test
python3 scripts/check.py
python3 scripts/bench.py
```
