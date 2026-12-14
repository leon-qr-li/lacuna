"""deploy/teardown.py against fake Cloudflare + DigitalOcean APIs: plan changes nothing, apply deletes the
server and everything around it but never the backup buckets, refuses when a backup bucket is missing,
and audio-check finds objects the backup refers to that the bucket lacks."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "deploy"))
import provision  # noqa: E402
import teardown  # noqa: E402

sys.path.pop(0)


class Fake:
    def __init__(self, buckets=("lacuna-backup", "lacuna-audio")):
        self.writes: list[tuple[str, str]] = []
        self.buckets = list(buckets)
        self.droplets = [{"id": 1, "name": "lacuna", "status": "off"}]
        self.volumes = [{"id": "v1", "name": "lacuna-data", "size_gigabytes": 100, "droplet_ids": []}]
        self.snaps = [{"id": "s1", "name": "lacuna-data-20261213", "tags": ["lacuna"]},
                      {"id": "s2", "name": "someone-else", "tags": []}]
        self.dns = [{"id": "d1", "name": "lacunastudio.app", "content": "t1.cfargotunnel.com"},
                    {"id": "d2", "name": "preview.lacunastudio.app", "content": "t1.cfargotunnel.com"},
                    {"id": "d3", "name": "www.lacunastudio.app", "content": "elsewhere.example"}]
        self.apps = [{"id": "a1", "name": "LACUNA", "domain": "lacunastudio.app"},
                     {"id": "a2", "name": "LACUNA admin", "domain": "admin.lacunastudio.app"},
                     {"id": "a3", "name": "Other", "domain": "other.example"}]
        self.tokens = [{"id": "k1", "name": "lacuna-server-backup"}, {"id": "k2", "name": "deploy-token-of-ci"}]
        self.registry = True

    def cf(self, method, path, body=None):
        if method != "GET":
            self.writes.append((method, path))
        p = path.split("?")[0]
        ok = lambda r: (200, {"success": True, "result": r})
        if p == "/zones":
            return ok([{"id": "zone1", "account": {"id": "acc1"}}])
        if p.endswith("/cfd_tunnel"):
            return ok([{"id": "t1", "name": "lacuna"}] if ("DELETE", "/accounts/acc1/cfd_tunnel/t1") not in self.writes else [])
        if "/cfd_tunnel/" in p:
            return ok({})
        if p.endswith("/dns_records"):
            return ok(self.dns)
        if "/dns_records/" in p:
            self.dns = [r for r in self.dns if r["id"] != p.rsplit("/", 1)[1]]
            return ok({})
        if p.endswith("/access/apps"):
            return ok(self.apps)
        if "/access/apps/" in p:
            self.apps = [x for x in self.apps if x["id"] != p.rsplit("/", 1)[1]]
            return ok({})
        if "/access/service_tokens" in p:
            return ok([] if method == "GET" else {})
        if p == "/user/tokens":
            return ok(self.tokens)
        if p.startswith("/user/tokens/"):
            self.tokens = [t for t in self.tokens if t["id"] != p.rsplit("/", 1)[1]]
            return ok({})
        if "/challenges/widgets" in p:
            return 403, {"success": False, "errors": [{"code": 10000}]}
        if p.endswith("/r2/buckets"):
            assert method == "GET", "buckets are never touched"
            return ok({"buckets": [{"name": b} for b in self.buckets]})
        raise AssertionError(f"unexpected Cloudflare call {method} {path}")

    def do(self, method, path, body=None):
        if method != "GET":
            self.writes.append((method, path))
        p = path.split("?")[0]
        if p == "/v2/droplets":
            return 200, {"droplets": self.droplets}
        if p.startswith("/v2/droplets/"):
            self.droplets = [d for d in self.droplets if str(d["id"]) != p.rsplit("/", 1)[1]]
            return 204, {}
        if p == "/v2/volumes":
            return 200, {"volumes": self.volumes}
        if p.startswith("/v2/volumes/"):
            if method == "DELETE":
                self.volumes = []
                return 204, {}
            return 200, {"volume": self.volumes[0]}
        if p == "/v2/snapshots":
            kind = path.split("resource_type=", 1)[1].split("&")[0] if "resource_type=" in path else "volume"
            return 200, {"snapshots": self.snaps if kind == "volume" else []}
        if p.startswith("/v2/snapshots/"):
            self.snaps = [s for s in self.snaps if s["id"] != p.rsplit("/", 1)[1]]
            return 204, {}
        if p == "/v2/firewalls":
            return 200, {"firewalls": [{"id": "f1", "name": "lacuna-no-inbound"}]}
        if p.startswith("/v2/firewalls/"):
            return 204, {}
        if p == "/v2/registry":
            if method == "DELETE":
                self.registry = False
                return 204, {}
            return (200, {"registry": {"name": "lacunastudio"}}) if self.registry else (404, {})
        if p in ("/v2/reserved_ips", "/v2/load_balancers", "/v2/databases", "/v2/apps", "/v2/kubernetes/clusters"):
            return 200, {}
        raise AssertionError(f"unexpected DigitalOcean call {method} {path}")


def clients(fake):
    cf_http = provision.Http("https://cf", "cf-token")
    cf_http.send = fake.cf
    do_http = provision.Http("https://do", "do-token")
    do_http.send = fake.do
    return provision.Cloudflare(cf_http), provision.DigitalOcean(do_http, sleep=lambda s: None)


def test_plan_changes_nothing(capsys):
    fake = Fake()
    teardown.run("plan", *clients(fake))
    assert fake.writes == []
    out = capsys.readouterr().out
    assert "would delete server: lacuna" in out and "kept: R2 buckets lacuna-backup, lacuna-audio" in out


def test_apply_deletes_everything_but_the_backup(capsys):
    fake = Fake()
    teardown.run("apply", *clients(fake))
    assert fake.droplets == [] and fake.volumes == [] and not fake.registry
    assert [s["id"] for s in fake.snaps] == ["s2"]             # someone else's snapshot stays
    assert [r["id"] for r in fake.dns] == ["d3"]               # only the tunnel's records go
    assert [a["id"] for a in fake.apps] == ["a3"]
    assert [t["name"] for t in fake.tokens] == ["deploy-token-of-ci"]
    assert ("DELETE", "/accounts/acc1/cfd_tunnel/t1") in fake.writes
    assert ("DELETE", "/v2/firewalls/f1") in fake.writes
    assert not any("r2" in path for _, path in fake.writes)
    out = capsys.readouterr().out
    assert "left at DigitalOcean: servers 0, volumes 0" in out
    assert "cf-token" not in out and "do-token" not in out


def test_apply_refuses_without_both_backup_buckets():
    fake = Fake(buckets=("lacuna-backup",))
    try:
        teardown.run("apply", *clients(fake))
    except provision.ProvisionError as e:
        assert "nothing deleted" in str(e)
    else:
        raise AssertionError("apply went ahead without the audio bucket")
    assert fake.writes == []


def test_audio_check(tmp_path):
    ep = tmp_path / "data" / "workspace" / "ep1"
    ep.mkdir(parents=True)
    (ep / "audio_store.json").write_text(json.dumps({"files": [
        {"rel": "a.wav", "key": "audio/aa", "size": 10}, {"rel": "b.wav", "key": "audio/bb", "size": 20}]}))
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"Contents": [{"Key": "audio/aa", "Size": 10}, {"Key": "audio/bb", "Size": 20}]}))
    assert teardown.audio_check(tmp_path / "data", keys) == (2, 0)
    keys.write_text(json.dumps({"Contents": [{"Key": "audio/aa", "Size": 10}, {"Key": "audio/bb", "Size": 19}]}))
    assert teardown.audio_check(tmp_path / "data", keys) == (2, 1)
    keys.write_text("")                                         # an empty bucket
    assert teardown.audio_check(tmp_path / "data", keys) == (2, 2)
    assert teardown.main(["audio-check", str(tmp_path / "data"), str(keys)]) == 1
