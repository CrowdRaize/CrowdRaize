"""Regenerate failed deck/proposal, download all ready documents, publish the PoC. SEED_PASSWORD from env."""
import json, os, sys, time, urllib.request
from urllib.error import HTTPError
BASE = "http://localhost:8000/api/v1"; OUT, SID = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
TOK = {"v": "", "t": 0.0}
def token():
    if time.time() - TOK["t"] > 600:
        TOK["v"] = call("/auth/login", {"email": os.environ.get("FOUNDER_EMAIL", "founder1@demo.crowdraise.app"), "password": os.environ["SEED_PASSWORD"]}, "POST", auth=False)["access_token"]; TOK["t"] = time.time()
    return TOK["v"]
def call(path, body=None, method="GET", expected=(200, 201, 202), auth=True):
    for _ in range(12):
        h = {"Content-Type": "application/json", "X-Client": "web"}
        if auth: h["Authorization"] = "Bearer " + token()
        r = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=180) as resp: status, raw = resp.status, resp.read()
        except HTTPError as e: status, raw = e.code, e.read()
        except OSError: status, raw = 599, b""
        try: data = json.loads(raw) if raw else None
        except ValueError: data, status = None, 598
        if status in expected: return data
        if status in (429, 502, 503, 504, 598, 599): time.sleep(10); continue
        raise RuntimeError(f"{method} {path} -> {status}: {json.dumps(data)[:400]}")
    raise RuntimeError(f"{method} {path}: gave up")
listing = call(f"/startups/{SID}/artifacts")
if (listing["kinds"]["feasibility"].get("latest") or {}).get("status") != "ready":
    print("generate all", call(f"/startups/{SID}/generate", None, "POST"), flush=True)
    listing = call(f"/startups/{SID}/artifacts")
for kind in ("deck", "proposal"):
    if (listing["kinds"][kind].get("latest") or {}).get("status") == "failed":
        print("request", kind, call(f"/startups/{SID}/artifacts/{kind}", {}, "POST"), flush=True)
t0 = time.time()
while time.time() - t0 < 1500:
    listing = call(f"/startups/{SID}/artifacts")
    arts = {k: (v.get("latest") or {}) for k, v in listing["kinds"].items()}
    sts = {k: a.get("status") for k, a in arts.items()}
    print(f"t+{int(time.time()-t0)}s {sts}", flush=True)
    if all(s in ("ready", "failed") for s in sts.values()): break
    time.sleep(20)
poc = call(f"/startups/{SID}/poc")["poc"]
json.dump({"artifacts": listing, "poc": poc}, open(f"{OUT}/handoff_result.json", "w"), indent=2)
for kind, a in arts.items():
    if a.get("status") == "ready":
        d = call(f"/artifacts/{a['id']}/download")
        url = d["url"].replace("://minio:9000", "://localhost:9000")
        with urllib.request.urlopen(url, timeout=60) as resp:
            open(f"{OUT}/{kind}.{'pptx' if kind == 'deck' else 'pdf'}", "wb").write(resp.read())
        json.dump(call(f"/artifacts/{a['id']}"), open(f"{OUT}/{kind}.content.json", "w"), indent=2)
        print("saved", kind, flush=True)
if poc.get("latest_version") and not poc.get("live_version"):
    pub = call(f"/pocs/{poc['poc_id']}/versions/{poc['latest_version']}/publish", {"acknowledge_soft_failures": True}, "POST")
    json.dump(pub, open(f"{OUT}/poc_publish.json", "w"), indent=2)
    print("published", json.dumps(pub)[:600], flush=True)
print("DONE", flush=True)
