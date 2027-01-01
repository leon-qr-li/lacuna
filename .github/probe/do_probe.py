"""Temporary: dump the DigitalOcean account's billable resources and billing to out.json (encrypted by the workflow)."""
import json, os, urllib.request, urllib.error
T = os.environ["DIGITALOCEAN_TOKEN"]
def get(p):
    r = urllib.request.Request("https://api.digitalocean.com" + p, headers={"Authorization": "Bearer " + T, "User-Agent": "lacuna-probe"})
    try:
        with urllib.request.urlopen(r, timeout=60) as x:
            return x.status, json.loads(x.read() or b"{}")
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read() or b"{}")
        except ValueError: return e.code, {}
    except Exception as e:
        return 0, {"err": str(e)}
out = {}
paths = ["/v2/account", "/v2/customers/my/balance", "/v2/customers/my/billing_history?per_page=50",
         "/v2/customers/my/invoices?per_page=20", "/v2/droplets?per_page=200", "/v2/volumes?per_page=200",
         "/v2/snapshots?per_page=200", "/v2/reserved_ips?per_page=200", "/v2/reserved_ipv6?per_page=200",
         "/v2/load_balancers?per_page=200", "/v2/databases", "/v2/apps", "/v2/kubernetes/clusters",
         "/v2/registry", "/v2/registry/subscription", "/v2/registries", "/v2/spaces/keys", "/v2/cdn/endpoints",
         "/v2/projects?per_page=200", "/v2/firewalls", "/v2/images?private=true&per_page=200",
         "/v2/monitoring/alerts", "/v2/uptime/checks", "/v2/functions/namespaces", "/v2/droplets/autoscale",
         "/v2/vpcs", "/v2/domains", "/v2/certificates", "/v2/nfs", "/v2/gen-ai/agents", "/v2/partner_network_connect/attachments"]
for p in paths:
    out[p] = get(p)
st, inv = out["/v2/customers/my/invoices?per_page=20"]
if st == 200:
    items = ([inv.get("invoice_preview")] if inv.get("invoice_preview") else []) + (inv.get("invoices") or [])[:3]
    for i in items:
        u = i.get("invoice_uuid")
        if u:
            out[f"inv:{u}"] = get(f"/v2/customers/my/invoices/{u}?per_page=200")
            out[f"sum:{u}"] = get(f"/v2/customers/my/invoices/{u}/summary")
st, pr = out["/v2/projects?per_page=200"]
for p in (pr.get("projects") or []) if st == 200 else []:
    out["res:" + p["id"]] = get(f"/v2/projects/{p['id']}/resources?per_page=200")
json.dump(out, open("out.json", "w"))
print("statuses:", {k: v[0] for k, v in out.items()})
