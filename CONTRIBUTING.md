# Contributing

Focused bug fixes, compatibility checks, and measured optimizations are welcome.

## Scope

Marrow focuses on a small standalone RESP2 server with zero external runtime dependencies. Open an issue before proposing new persistence formats, new data structures, RESP3, authentication, or clustering.

## Local setup

Building and running Marrow requires Blood `0.0.19` (pinned in [package.blood](package.blood)) and Clang 16+. Running the differential and benchmark scripts also requires Python 3, `redis-server`, and `redis-benchmark` on `PATH`.

## Checks

Run these checks before opening a pull request. Run `python3 scripts/bench.py` when changing hot paths or I/O.

```bash
blood check
blood lint --dead --entry marrow.main src/main.blood src/server.blood src/uring.blood src/resp.blood src/commands.blood src/store.blood src/aof.blood src/commands_tests.blood
blood test
python3 scripts/check.py
python3 scripts/bench.py
```

## Testing and benchmarks

Keep tests proportional to risk and use explicit timestamps instead of sleeps. Run differential and benchmark checks only against disposable loopback instances. When changing performance-sensitive code, include reproducible before and after numbers from the same machine.

## Pull requests

Keep diffs small and focused on one change. Write code, comments, documentation, and commit messages in English. Contributions are licensed under the MIT License in [LICENSE](LICENSE).
