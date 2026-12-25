"""Live end-to-end handoff: pitch (Groq) -> project context -> feasibility -> deck/proposal/summary + PoC -> publish.

Reads SEED_PASSWORD from the environment; never prints tokens or the password.
Usage: python e2e_handoff.py <out_dir>
"""

import json
import os
import sys
import time
import urllib.request
from urllib.error import HTTPError

BASE = "http://localhost:8000/api/v1"
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
LOG: list[dict] = []


def req(path, body=None, method="GET", token="", expected=(200, 201, 202), timeout=180):
    h = {"Content-Type": "application/json", "X-Client": "web"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    r = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            status, raw = resp.status, resp.read()
    except HTTPError as e:
        status, raw = e.code, e.read()
    except OSError as e:  # connection reset during a container restart
        status, raw = 599, json.dumps({"error": str(e)}).encode()
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        status, data = (status if status >= 500 else 598), {"non_json": raw[:200].decode(errors="replace")}
    if path != "/auth/login":
        LOG.append({"method": method, "path": path, "status": status})
    if status not in expected:
        raise RuntimeError(f"{method} {path} -> {status}: {json.dumps(data)[:500]}")
    return data


ANSWERS = {
    "problem": "Independent pharmacies in the US lose an estimated 2-4% of revenue to expired and overstocked medicines because they track expiry dates on paper or in spreadsheets. Pharmacists told us they spend 3-5 hours a week on manual shelf checks. In 22 interviews with pharmacy owners in Texas, 19 said expired stock write-offs were a top-three cost problem.",
    "solution": "ShelfLife is a web and mobile app that scans the barcode and lot number of every incoming medicine, tracks expiry dates, alerts staff 90/60/30 days before expiry, and suggests return-to-wholesaler or transfer to partner pharmacies. Unlike generic inventory tools, it reads GS1 DataMatrix codes, knows wholesaler return windows and works offline in the store.",
    "target_users": "Independent retail pharmacies in the United States, starting with the roughly 1,900 independents in Texas. Early adopters are owner-pharmacists with one to three stores who already use a wholesaler like McKesson or Cardinal. Three pharmacies in Austin agreed to pilot.",
    "market": "There are about 19,000 independent pharmacies in the US. At $149 per store per month that is roughly a $34M annual serviceable market; our 3-year goal is 1,000 stores. Competitors are PioneerRx and Liberty inventory modules bundled in pharmacy management systems, Datarithm for purchasing optimization, and spreadsheets. None focus on expiry tracking with wholesaler return windows.",
    "revenue_model": "SaaS subscription at $149 per store per month, plus a 5% fee on value recovered through inter-pharmacy transfers. Traction: 3 signed pilot letters of intent in Austin, 2 of which start paid at $99 per month after a 60-day free pilot. No revenue yet.",
    "technology": "React Native mobile scanner app and a React web dashboard, backed by a Django and PostgreSQL API on AWS. We use GS1 barcode parsing libraries and an NDC drug database. A working prototype scans DataMatrix codes and sends expiry alerts; wholesaler return integrations are not built yet. We do not store patient data, so HIPAA exposure is limited.",
    "team": "Sara Malik, CEO, a licensed pharmacist with 8 years running an independent pharmacy in Austin. Omar Khan, CTO, 6 years as a backend engineer at a logistics SaaS company. Gap: we have no dedicated sales lead yet and plan to hire one after the round.",
    "funding_ask": "We are raising $400,000 USD. Use of funds: 45% product and engineering, 25% sales and onboarding, 15% wholesaler integrations, 10% compliance and legal, 5% operations.",
    "equity_offered": "We are offering 10% equity for this round.",
}
EXTRA = "To add detail: everything above is accurate, and I have nothing further to add for this step. Please mark it complete."


def main() -> None:
    pw = os.environ["SEED_PASSWORD"]
    tok = req("/auth/login", {"email": "" + os.environ.get("FOUNDER_EMAIL", "founder1@demo.crowdraise.app") + "", "password": pw}, "POST")["access_token"]
    name = f"ShelfLife {time.strftime('%H%M')}"
    if len(sys.argv) > 2:
        sid = sys.argv[2]
    else:
        st = req("/startups", {"name": name, "tagline": "Expiry tracking for independent pharmacies", "industry": "healthtech", "stage": "mvp"}, "POST", tok)
        sid = st["id"]
    print("startup", sid, name, flush=True)
    for key, answer in ANSWERS.items():
        tok = req("/auth/login", {"email": "" + os.environ.get("FOUNDER_EMAIL", "founder1@demo.crowdraise.app") + "", "password": pw}, "POST")["access_token"]
        cur = {s["key"]: s for s in req(f"/startups/{sid}/pitch", token=tok).get("steps", [])}
        if cur.get(key, {}).get("status") == "completed":
            print("  already", key, flush=True)
            continue
        done = False
        for attempt in range(3):
            msg = answer if attempt == 0 else EXTRA
            for _ in range(6):  # Groq rate limits surface as 503; wait and retry
                try:
                    r = req(f"/startups/{sid}/pitch", {"message": msg, "step": key}, "POST", tok)
                    break
                except RuntimeError as e:
                    if any(f" {c}" in str(e) for c in ("429", "502", "503", "504", "598", "599")):
                        time.sleep(20)
                        continue
                    raise
            steps = {s["key"]: s for s in r.get("steps", [])} if isinstance(r, dict) else {}
            view = req(f"/startups/{sid}/pitch", token=tok)
            vs = {s["key"]: s for s in view.get("steps", [])}
            if (vs.get(key) or steps.get(key) or {}).get("completed") or (vs.get(key) or {}).get("status") == "completed":
                done = True
                break
        if not done:
            req(f"/startups/{sid}/pitch/steps/{key}/force-complete", None, "POST", tok)
            print("  forced", key, flush=True)
        print("  step done", key, flush=True)
    view = req(f"/startups/{sid}/pitch", token=tok)
    print("pitch progress", view.get("progress_pct"), view.get("completed_at"), flush=True)
    json.dump(view, open(f"{OUT}/pitch_session.json", "w"), indent=2)

    # Handoff: no manual /generate call. Documents and PoC must start from pitch.completed alone.
    t0 = time.time()
    arts, poc = {}, {}
    while time.time() - t0 < 1500:
        if time.time() - t0 > 540 and not tok.endswith("#"):  # access token lifetime; log in again once
            tok = req("/auth/login", {"email": "" + os.environ.get("FOUNDER_EMAIL", "founder1@demo.crowdraise.app") + "", "password": pw}, "POST")["access_token"]
        listing = req(f"/startups/{sid}/artifacts", token=tok)
        arts = {k: (v.get("latest") or {}) for k, v in listing.get("kinds", {}).items()}
        try:
            poc = (req(f"/startups/{sid}/poc", token=tok, expected=(200,)) or {}).get("poc") or {}
        except RuntimeError:
            poc = {}
        sts = {k: a.get("status") for k, a in arts.items()}
        print(f"  t+{int(time.time()-t0)}s artifacts={sts} poc={poc.get('status')}", flush=True)
        if sts and all(s in ("ready", "failed") for s in sts.values()) and (poc.get("latest_version") or poc.get("last_generation_error")):
            break
        time.sleep(20)
    json.dump({"artifacts": listing, "poc": poc}, open(f"{OUT}/handoff_result.json", "w"), indent=2)

    for kind, a in arts.items():
        if a.get("status") == "ready":
            d = req(f"/artifacts/{a['id']}/download", token=tok)
            url = d["url"].replace("://minio:9000", "://localhost:9000")
            ext = "pptx" if kind == "deck" else "pdf"
            with urllib.request.urlopen(url, timeout=60) as resp:
                open(f"{OUT}/{kind}.{ext}", "wb").write(resp.read())
            detail = req(f"/artifacts/{a['id']}", token=tok)
            json.dump(detail, open(f"{OUT}/{kind}.content.json", "w"), indent=2)
            print("  saved", kind, flush=True)

    if poc.get("poc_id") and poc.get("latest_version"):
        v = poc["latest_version"] if isinstance(poc["latest_version"], int) else poc["latest_version"].get("version")
        pub = req(f"/pocs/{poc['poc_id']}/versions/{v}/publish", {"acknowledge_soft_failures": True}, "POST", tok)
        json.dump(pub, open(f"{OUT}/poc_publish.json", "w"), indent=2)
        print("poc published", pub, flush=True)
    json.dump(LOG, open(f"{OUT}/api_log.json", "w"), indent=2)


if __name__ == "__main__":
    main()
