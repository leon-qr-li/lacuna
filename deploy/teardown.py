"""Take LACUNA offline and stop its running costs, keeping the off-site backup (decision 2026-12-14-offline).

    python deploy/teardown.py plan                      # list what would be deleted / kept, change nothing
    python deploy/teardown.py apply                     # delete it (run only after the backup was verified)
    python deploy/teardown.py audio-check <dir> <keys>  # every audio_store.json under <dir> points at objects
                                                        # listed in <keys> (aws s3api list-objects-v2 JSON)

Run by .github/workflows/teardown.yml, which first verifies the restic backup in R2 in full (restic check
--read-data) and that the audio bucket holds every object the backup's audio_store.json files list.

Deleted: the DigitalOcean server (clean shutdown first), its data volume, the volume snapshots, the firewall
and the container registry; on Cloudflare the tunnel, its DNS records, the Access applications of the site,
staging and admin, the deploy-check service tokens, the server's narrow API tokens and the Turnstile widget.

Kept (they are the backup, or cost nothing): the R2 buckets lacuna-backup (restic, nightly snapshots of /data)
and lacuna-audio (audio of episodes moved to cold storage), the domain and its zone (email routing, Resend
records), the Access invite list and policies, the repository and its secrets (BACKUP_PASSWORD and
CLOUDFLARE_API_TOKEN are what a restore needs). Bringing it back = Provision apply (recreates everything),
restore the newest restic snapshot onto the new volume (deploy/README.md), Provision recreate.

Like provision.py, nothing secret or identifying is printed (the repo and its logs are public).
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from provision import (ACCESS_APP, ADMIN_APP, AUDIO_BUCKET, BUCKET, DEPLOY_TOKEN, FIREWALL, NAME,  # noqa: E402
                       PREVIEW_APP, TAG, TOKEN_AUDIO, TOKEN_AUDIO_READ, TOKEN_BACKUP, TOKEN_INVITES,
                       TURNSTILE_WIDGET, VOLUME, Cloudflare, DigitalOcean, Http, ProvisionError, log, need)

SERVER_TOKENS = (TOKEN_BACKUP, TOKEN_INVITES, TOKEN_AUDIO, TOKEN_AUDIO_READ)
KEPT_BUCKETS = (BUCKET, AUDIO_BUCKET)


# ------------------------------------------------------------------------------------------ DigitalOcean
def do_items(do: DigitalOcean) -> dict:
    """What LACUNA has at DigitalOcean: {kind: [(id, label)]}."""
    out: dict[str, list] = {}
    out["server"] = [(d["id"], d.get("name", "")) for d in do.droplets()]
    vols = do.http("GET", f"/v2/volumes?name={VOLUME}").get("volumes") or []
    out["data volume"] = [(v["id"], f"{v.get('name')} {v.get('size_gigabytes')} GB") for v in vols]
    snaps = do.http("GET", "/v2/snapshots?resource_type=volume&per_page=200").get("snapshots") or []
    snaps += do.http("GET", "/v2/snapshots?resource_type=droplet&per_page=200").get("snapshots") or []
    out["snapshot"] = [(s["id"], s.get("name", "")) for s in snaps
                       if TAG in (s.get("tags") or []) or str(s.get("name", "")).startswith((VOLUME, NAME))]
    fws = do.http("GET", "/v2/firewalls?per_page=200").get("firewalls") or []
    out["firewall"] = [(f["id"], f["name"]) for f in fws if f.get("name") == FIREWALL]
    status, reg = do.http.send("GET", "/v2/registry")
    out["container registry"] = [(reg["registry"]["name"], reg["registry"]["name"])] if status == 200 else []
    return out


def do_delete(do: DigitalOcean, items: dict, sleep=time.sleep) -> None:
    for d in do.droplets():
        do.remove(d)                    # clean shutdown, then delete (provision.py)
    for vid, label in items["data volume"]:
        for _ in range(60):             # detached once the server is gone
            if not (do.http("GET", f"/v2/volumes/{vid}")["volume"].get("droplet_ids")):
                break
            sleep(5)
        do.http("DELETE", f"/v2/volumes/{vid}")
        log(f"deleted the data volume ({label.split(' ', 1)[-1]})")
    for sid, _ in items["snapshot"]:
        do.http("DELETE", f"/v2/snapshots/{sid}")
    if items["snapshot"]:
        log(f"deleted {len(items['snapshot'])} snapshot(s)")
    for fid, _ in items["firewall"]:
        do.http("DELETE", f"/v2/firewalls/{fid}")
        log("deleted the firewall")
    if items["container registry"]:
        do.http("DELETE", "/v2/registry")
        log("deleted the container registry")


def do_left(do: DigitalOcean) -> dict:
    """Everything billable left in the DigitalOcean account (counts), to confirm it is empty."""
    counts = {}
    for kind, path, key in (("servers", "/v2/droplets", "droplets"), ("volumes", "/v2/volumes", "volumes"),
                            ("snapshots", "/v2/snapshots", "snapshots"), ("reserved IPs", "/v2/reserved_ips", "reserved_ips"),
                            ("load balancers", "/v2/load_balancers", "load_balancers"),
                            ("databases", "/v2/databases", "databases"), ("apps", "/v2/apps", "apps"),
                            ("kubernetes clusters", "/v2/kubernetes/clusters", "kubernetes_clusters")):
        status, body = do.http.send("GET", f"{path}?per_page=200")
        counts[kind] = len(body.get(key) or []) if status == 200 else "?"
    status, _ = do.http.send("GET", "/v2/registry")
    counts["container registry"] = 1 if status == 200 else 0
    return counts


# ------------------------------------------------------------------------------------------ Cloudflare
def cf_items(cf: Cloudflare) -> dict:
    a, z = cf.account, cf.zone
    hosts = {cf.domain, cf.preview, cf.admin}
    out: dict[str, list] = {}
    out["tunnel"] = [(t["id"], t["name"]) for t in cf.r("GET", f"/accounts/{a}/cfd_tunnel?name={NAME}&is_deleted=false") or []]
    recs = cf.r("GET", f"/zones/{z}/dns_records?type=CNAME&per_page=100") or []
    out["DNS record"] = [(r["id"], r["name"]) for r in recs
                         if r["name"] in hosts and str(r.get("content", "")).endswith(".cfargotunnel.com")]
    apps = cf.r("GET", f"/accounts/{a}/access/apps") or []
    out["Access application"] = [(x["id"], x.get("name", "")) for x in apps
                                 if x.get("name") in (ACCESS_APP, PREVIEW_APP, ADMIN_APP)
                                 or str(x.get("domain", "")).split("/")[0] in hosts]
    toks = cf.r("GET", f"/accounts/{a}/access/service_tokens") or []
    out["Access service token"] = [(t["id"], t["name"]) for t in toks if str(t.get("name", "")).startswith(DEPLOY_TOKEN)]
    out["server API token"] = [(t["id"], t["name"]) for t in cf.r("GET", "/user/tokens?per_page=100") or []
                               if t.get("name") in SERVER_TOKENS]
    try:
        widgets = cf.r("GET", f"/accounts/{a}/challenges/widgets") or []
    except ProvisionError:
        widgets = []                    # the token may lack Turnstile permission; there is none then anyway
    out["Turnstile widget"] = [(w["sitekey"], w["name"]) for w in widgets if w.get("name") == TURNSTILE_WIDGET]
    return out


def cf_delete(cf: Cloudflare, items: dict) -> None:
    a, z = cf.account, cf.zone
    for rid, name in items["DNS record"]:
        cf.r("DELETE", f"/zones/{z}/dns_records/{rid}")
        log(f"deleted the DNS record {name}")
    for tid, _ in items["tunnel"]:
        cf.http("DELETE", f"/accounts/{a}/cfd_tunnel/{tid}/connections", ok=(200, 204, 404))
        cf.r("DELETE", f"/accounts/{a}/cfd_tunnel/{tid}")
        log("deleted the tunnel")
    for aid, name in items["Access application"]:
        cf.r("DELETE", f"/accounts/{a}/access/apps/{aid}")
        log(f"deleted the Access application {name}")
    for sid, _ in items["Access service token"]:
        cf.r("DELETE", f"/accounts/{a}/access/service_tokens/{sid}")
    if items["Access service token"]:
        log(f"deleted {len(items['Access service token'])} Access service token(s)")
    for tid, name in items["server API token"]:
        cf.r("DELETE", f"/user/tokens/{tid}")
        log(f"deleted the API token {name}")
    for key, _ in items["Turnstile widget"]:
        cf.r("DELETE", f"/accounts/{a}/challenges/widgets/{key}")
        log("deleted the Turnstile widget")


def kept_buckets(cf: Cloudflare) -> list[str]:
    names = [b["name"] for b in (cf.r("GET", f"/accounts/{cf.account}/r2/buckets") or {}).get("buckets", [])]
    return [b for b in KEPT_BUCKETS if b in names]


# ------------------------------------------------------------------------------------------ backup checks
def audio_check(root: Path, keys_file: Path) -> tuple[int, int]:
    """(objects the backup's audio_store.json files list, how many of them the bucket lacks or holds at a
    different size)."""
    listing = json.loads(keys_file.read_text() or "{}")
    if isinstance(listing, dict):
        listing = listing.get("Contents") or []
    have = {o["Key"]: int(o.get("Size") or 0) for o in listing}
    wanted: dict[str, int] = {}
    for f in root.rglob("audio_store.json"):
        try:
            store = json.loads(f.read_text())
        except ValueError as e:
            raise ProvisionError(f"an audio_store.json in the backup does not parse ({e})") from e
        for rec in store.get("files") or []:
            if rec.get("key"):
                wanted[rec["key"]] = int(rec.get("size") or 0)
    missing = [k for k, size in wanted.items() if have.get(k) != size]
    return len(wanted), len(missing)


# ------------------------------------------------------------------------------------------ main
def show(title: str, items: dict) -> None:
    for kind, found in items.items():
        log(f"{title} {kind}: " + (", ".join(str(label) for _, label in found) if found else "none"))


def run(mode: str, cf: Cloudflare, do: DigitalOcean) -> None:
    d_items, c_items = do_items(do), cf_items(cf)
    verb = "deleting" if mode == "apply" else "would delete"
    show(f"DigitalOcean, {verb}", d_items)
    show(f"Cloudflare, {verb}", c_items)
    log("kept: R2 buckets " + (", ".join(kept_buckets(cf)) or "NONE FOUND"))
    if mode != "apply":
        return
    if set(kept_buckets(cf)) != set(KEPT_BUCKETS):
        raise ProvisionError("a backup bucket is missing; nothing deleted")
    do_delete(do, d_items)
    cf_delete(cf, c_items)
    left = do_left(do)
    log("left at DigitalOcean: " + ", ".join(f"{k} {v}" for k, v in left.items()))
    log("left on Cloudflare: " + ", ".join(f"{k} {len(v)}" for k, v in cf_items(cf).items()))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv[:1] == ["audio-check"] and len(argv) == 3:
            n, missing = audio_check(Path(argv[1]), Path(argv[2]))
            log(f"audio bucket: {n} object(s) listed by the backup, {missing} missing")
            if missing:
                raise ProvisionError(f"{missing} audio object(s) the backup needs are not in {AUDIO_BUCKET}")
            return 0
        if len(argv) != 1 or argv[0] not in ("plan", "apply"):
            print(__doc__)
            return 2
        cf = Cloudflare(Http("https://api.cloudflare.com/client/v4", need("CLOUDFLARE_API_TOKEN")))
        do = DigitalOcean(Http("https://api.digitalocean.com", need("DIGITALOCEAN_TOKEN")))
        run(argv[0], cf, do)
    except ProvisionError as e:
        print(f"::error::{e}" if os.environ.get("GITHUB_ACTIONS") == "true" else f"error: {e}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
