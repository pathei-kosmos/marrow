# Loopback baseline

All measurements ran with `Blood 0.0.19`, `Redis 8.12.2`, `redis-benchmark 8.12.2`, and `Python 3.13.18` on a single x86_64 Linux host with six CPUs. One server ran at a time on loopback with persistence off except in the append-only log section.

Marrow uses Blood's `std.sys.Uring` (`io_uring` on Linux with multishot receives, provided buffers, batched sends, bounded active completion harvest of up to `32` nonblocking polls, and batch AOF group commit) with automatic `std.sys.Poll` fallback. `scripts/bench.py` compiles Marrow once with `blood build marrow.main --release --opt 3 --lto thin` before running measurements.

Marrow beats Redis `8.12.2` on pipeline `16`, `16 KiB` writes, `1,000,000` unique inserts, `everysec` AOF, and memory at every tested key count (`91.0 MiB` versus `101.7 MiB` at `1M` keys and `4.8 MiB` versus `20.3 MiB` after `DEL`). At pipeline `1`, the two servers sit within `~1%` to `1.5%`, with `GET` and `INCR` slightly ahead and `SET` slightly behind in the paired v0.5.0 run. At pipeline `16`, `p99` latency drops from `0.239` to `0.279 ms` for Redis to `0.103 ms` for Marrow. Idle CPU with no traffic measures `0.0%`, while bounded active polling trades extra CPU during light single-client traffic (`99.5%` versus `56.0%` at `1 / 1`) for lower latency (`0.015 ms` versus `0.023 ms` `p50`).

## Sustained workloads

Each run used `16` clients and `10,000` 32-byte keys with warmup `100,000 * depth`, measuring `1.28M` requests at depth `1` and `16M` at depth `16` (`9.7` to `14.2 s` per run). Pipeline `1` shows paired v0.5.0 runs, while pipeline `16` compares v0.5.0 Marrow runs (`5.0` to `5.6 MiB` RSS) against the Redis baseline.

### Throughput and CPU

| Command | Pipeline | Marrow kreq/s | Redis kreq/s | Marrow CPU | Redis CPU |
| --- | --- | --- | --- | --- | --- |
| GET | 1 | 109.8 | 108.2 | 97.9% | 95.9% |
| SET | 1 | 110.7 | 111.7 | 98.8% | 98.3% |
| INCR | 1 | 112.5 | 111.3 | 99.7% | 97.1% |
| GET | 16 | 1639.8 | 1369.0 | 99.8% | 100.0% |
| SET | 16 | 1637.2 | 1129.8 | 99.7% | 99.8% |
| INCR | 16 | 1647.1 | 1310.9 | 99.8% | 100.0% |

### Tail latency

| Command | Pipeline | Marrow p99 ms | Redis p99 ms | Marrow p99.9 ms | Redis p99.9 ms |
| --- | --- | --- | --- | --- | --- |
| GET | 1 | 0.127 | 0.191 | 0.215 | 0.287 |
| SET | 1 | 0.127 | 0.103 | 0.207 | 0.175 |
| INCR | 1 | 0.095 | 0.103 | 0.119 | 0.119 |
| GET | 16 | 0.103 | 0.239 | 0.119 | 0.263 |
| SET | 16 | 0.103 | 0.279 | 0.127 | 0.347 |
| INCR | 16 | 0.103 | 0.247 | 0.119 | 0.275 |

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
| SET 16 KiB | 305.6 | 163.9 | 1.055 | 0.439 | 164.5 / 217.0 |

Tail `p99.9` ranged from `0.135` to `0.943 ms` for Marrow in the baseline rows versus `0.263` to `0.495 ms` for Redis. The `SET 16 KiB` row reflects the v0.5.0 build with the `io_uring` backpressure fix.

## Concurrency scaling

Each run issued `GET` over `10,000` 32-byte keys with `400k` requests at `1 / 1`, `1M` at `64 / 1`, and `16M` at `64 / 16`.

| Clients / Pipeline | Marrow kreq/s | Redis kreq/s | Marrow p99 ms | Redis p99 ms | CPU (Marrow / Redis) |
| --- | --- | --- | --- | --- | --- |
| 1 / 1 | 58.8 | 40.7 | 0.023 | 0.031 | 99.5% / 56.0% |
| 64 / 1 | 110.7 | 109.4 | 0.375 | 0.327 | 93.0% / 95.4% |
| 64 / 16 | 1617.6 | 1404.1 | 0.375 | 0.903 | 98.5% / 100.0% |

## Memory scaling

Each run inserted `1,000,000` unique sequential 32-byte `SET`s, verified them with pipelined `GET` and `DEL` in batches of `100`, sent `MEMORY PURGE` to Redis in `scripts/bench.py`, and waited `1 s` before the final sample. RSS measures resident process memory from `/proc/PID/smaps_rollup` rather than stored payload bytes.

Marrow inserted at `40.2` and `40.1 kreq/s` (mean `40.2 kreq/s`) with `p50` `0.022 ms`, `p99` `0.034 ms`, `p99.9` `0.043` to `0.045 ms`, and `85.5%` to `85.6%` CPU versus `35.3` and `35.4 kreq/s` (mean `35.3 kreq/s`), `p50` `0.024` to `0.025 ms`, `p99` `0.038 ms`, `p99.9` `0.049` to `0.051 ms`, and `50.1%` to `51.3%` CPU for Redis.

| Server | Empty | 10k keys | 100k keys | 1M keys | After DEL |
| --- | --- | --- | --- | --- | --- |
| Marrow | 4.4 MiB | 5.6 MiB | 14.5 MiB | 91.0 MiB | 4.8 MiB |
| Redis | 19.7 MiB | 20.4 MiB | 27.3 MiB | 101.7 MiB | 20.3 MiB |

Values show the mean of two reversed-order v0.5.0 runs. The 256 KiB `BytePool` chunks sit above glibc's `mmap` threshold, so freeing all keys unmaps them immediately (`4.8 MiB`, versus `79.1 MiB` in v0.4.0). The keyed open-addressing table with 32-byte entries cuts 1M-key RSS from `207.5 MiB` in v0.4.0 to `91.0 MiB`, while without `MEMORY PURGE` Redis's jemalloc retains roughly `71` to `85 MiB` at `+1 s` before settling at `20.3 MiB` once purged (over `4x` Marrow).

## Append-only log

Each run issued 32-byte `SET` commands from `16` clients at pipeline `16`, writing to a fresh `tmpfs`-backed temporary directory per run.

| Sync policy | Requests | Marrow kreq/s | Redis kreq/s | Marrow p99 ms | Redis p99 ms |
| --- | --- | --- | --- | --- | --- |
| everysec | 16,000,000 | 1616.0 | 801.5 | 0.103 | 0.391 |
| always | 50,000 | 1612.9 | 769.2 | 0.135 | 0.463 |

The `always` run lasted only `0.034` and `0.067` seconds on `tmpfs` (RAM), so those numbers reflect group-committed software overhead in memory rather than physical disk `fsync` latency where hardware sync dominates and throughput sits much closer to Redis.

## Verification scope

Blood static checks cover types, ownership, linear `Fd`, `Aof`, `ReadMap`, and `Uring` handles, and declared `needs` and `fails` effects. `verify.Model` exhaustively checked `22,621` command histories up to length `4` over two keys, three clock positions, and representative values for `SET`, `SET PX`, `INCR`, `DEL`, `GET`, `EXISTS`, and `TTL`, plus `1,555` AOF replay histories restarting across `SET`, `SET PX`, `PEXPIRE`, `PERSIST`, `DEL`, and clock steps. The `@budget(max_heap_allocs: 0)` test proves zero heap allocations across steady-state `PING`, `ECHO`, `GET` (hit and miss), `SET`, `INCR`, `DECR`, `TTL`, `PTTL`, and `EXISTS`.

Experimental checks include `30` other Blood unit, `std.sim`, `std.sys.MemFs`, and `std.sys.Signals.Test` tests covering `BytePool` reclamation and compaction, memory limit parsing, inline integer counters, `maxmemory` eviction, `std.sim.sim_fs_cut_sweep` simulated power-loss sweeps across AOF write, sync, and compaction edges, adaptive expiration sweeps, the KV, TTL, `SCAN`, and `INFO` commands, byte-by-byte AOF truncation, zero-padded crash tails, corrupted record headers and checksums, exclusive AOF locking, atomic multi-key AOF replay, replay after `PERSIST` and extended `EXPIRE`, `2x` auto-compaction growth, atomic compaction, table shrinking, and signal shutdown. `scripts/check.py` matched `73` replies against Redis `8.12.2` and tested `HELLO 2`, `64 KiB` binary payloads, extreme `PX` overflow handling, `MGET` limit enforcement, oversized incomplete input rejection, `16 KiB` pipelined `SET`s, `SHUT_WR` half-close, slow-consumer disconnect, live `RLIMIT_NOFILE` recovery, `SIGKILL` crash and tail truncation, `PERSIST` and extended `EXPIRE` recovery, stalled-client `SIGTERM` shutdown, `SIGTERM` flush in `everysec` mode, `BGREWRITEAOF` compaction, exclusive AOF locking, `MARROW_MAX_MEMORY` and eviction policies, `SCAN` pagination, filtered `INFO`, and `MARROW_ADDR`.

## Reproduce

Put `blood` (`0.0.19`) on `PATH` and run the commands below against fresh disposable servers on loopback ports `6380` and `16380`. `scripts/bench.py` compiles Marrow once with `blood build marrow.main --release --opt 3 --lto thin` before running measurements. Ignore the harmless `CONFIG` warning printed by `redis-benchmark`.

```bash
export PATH="$HOME/.blood/bin:$PATH"
blood check
blood test
python3 scripts/check.py
python3 scripts/bench.py
```
