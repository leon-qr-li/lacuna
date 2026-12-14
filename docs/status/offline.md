# Offline (2026-12-14) — DONE

Decision `docs/decisions/2026-12-14-offline.md`. Thread 「下线 LACUNA 并保留备份」.

- Tooling: `deploy/teardown.py` (plan / apply / audio-check), workflow **Take offline** (`teardown.yml`).
  Tests `tests/test_teardown.py`. PRs #246, #247.
- 2026-12-14 04:29Z verify run 49212507565: newest snapshot 2026-12-13T10:11Z (32 kept), restore size 2.9 GiB /
  637 files, repo 4.1 GiB, `check --read-data` clean; audio bucket 10 objects 2.45 GB, none missing.
- 04:37Z apply run 49213482043 (Leon: run now, don't wait for the nightly backup; changes after 12-13 10:11Z
  not kept): DigitalOcean server, volume, 4 snapshots, firewall, registry deleted (account now empty);
  Cloudflare tunnel, 3 DNS records, 3 Access apps, deploy service token, 4 server API tokens deleted.
- Disabled: workflows Deploy, Staging, Perf, Uptime check, Backup check; pipeline-watch scheduled task.
  Anthropic keys LACUNA-2026-11 and LACUNA-remote disabled (LACUNA already expired); auto-reload was off.
- Kept: R2 `lacuna-backup` + `lacuna-audio` (~6.6 GB, inside R2's 10 GB free tier), repo + secrets, domain.
- Not checked (dashboards not signed in on Leon-PC): Resend plan, Cloudflare paid subscriptions.
