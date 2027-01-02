**A symbol cache older than the newest eligible source is now reported stale
instead of fresh.** The Serena check compared nothing but the probe answer, so
a cache snapshot dated before the latest source edit could still resolve the
probe symbol and pass the gate. `scripts/index-preflight.py` now rejects a
cache whose newest file predates the newest eligible source, without starting
the language server, and the gate exits non-zero. A successful Serena rebuild
now marks the cache current even when Serena rewrote no file, so the repair
pass leaves the gate green instead of stale forever.
