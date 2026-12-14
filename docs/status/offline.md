# Offline (2026-12-14)

Decision `docs/decisions/2026-12-14-offline.md`. Thread 「下线 LACUNA 并保留备份」.

- Tooling: `deploy/teardown.py` (plan / apply / audio-check), workflow **Take offline** (`teardown.yml`:
  plan, verify = full restic read + audio bucket check, apply = verify then delete). Tests `tests/test_teardown.py`.
- 2026-12-14 04:10Z: Deploy, Staging, Perf workflows disabled; pipeline-watch scheduled task disabled.
- Next: verify the 10:00Z nightly backup, then apply; disable Uptime check + Backup check; disable Anthropic keys.
