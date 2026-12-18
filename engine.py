import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
import requests
import streamlit as st
from states import STATE_HUBS
from enricher import verify_phone, enrich_batch

SERPER_KEY = next((str(v).strip() for k, v in st.secrets.items() if "SERPER" in k.upper() and str(v).strip()), "")
WEB_URL = "https://google." + "serper.dev" + "/search"
MAP_URL = "https://google." + "serper.dev" + "/places"

BAD = {"yelp.com","yellowpages.com","bbb.org","mapquest.com","facebook.com","linkedin.com","instagram.com","twitter.com","x.com","youtube.com","tiktok.com","indeed.com","glassdoor.com","chamberofcommerce.com","dnb.com","zoominfo.com","crunchbase.com","wikipedia.org","reddit.com","healthgrades.com","zocdoc.com","vitals.com","webmd.com","angi.com","homeadvisor.com","thumbtack.com","houzz.com","nextdoor.com","manta.com","care.com","caring.com","seniorly.com","aplaceformom.com","sharecare.com"}

def root(u):
    try:
        n = urlparse(u).netloc.lower().strip()
        return n[4:] if n.startswith("www.") else n
    except Exception:
        return ""

def valid(u):
    d = root(u)
    return bool(d and "." in d and not d.endswith((".gov", ".edu")) and not any(b == d or d.endswith("." + b) for b in BAD))

def build_matrix(ind, loc):
    c = loc.strip().lower()
    if c in STATE_HUBS:
        cities = STATE_HUBS[c][1]
    else:
        cities = next((hubs for _, (code, hubs) in STATE_HUBS.items() if c == code.lower()), [f"{p} {loc.strip()}".strip() for p in ("", "North", "South", "East", "West", "Downtown", "Metro")])
    angles = [ind, f"{ind} services", f"{ind} company"]
    return [f"{a} in {city}" for city in cities[:15] for a in angles][:36]

def hit_serper(url, q, key_name):
    hdrs = {"X-API-KEY": SERPER_KEY, "Content-Type": "application/json"}
    payload = {"q": q, "gl": "us", "hl": "en"} if key_name == "places" else {"q": q, "gl": "us", "hl": "en", "num": 20}
    r = requests.post(url, headers=hdrs, json=payload, timeout=12)
    data = r.json()
    if r.status_code != 200:
        return [], data.get("message", f"HTTP {r.status_code}")
    return data.get(key_name, list()), ""

def discover_businesses(industry, location):
    if not SERPER_KEY:
        st.error("Serper API key missing in Streamlit Secrets! Add SERPER_API_KEY in Settings -> Secrets.")
        return list(), 0

    queries = build_matrix(industry, location)
    raw, errors = list(), set()

    with ThreadPoolExecutor(max_workers=25) as pool:
        futs = [pool.submit(hit_serper, WEB_URL, q, "organic") for q in queries] + [pool.submit(hit_serper, MAP_URL, q, "places") for q in queries]
        for f in as_completed(futs):
            items, err = f.result()
            if err:
                errors.add(err)
            for it in items:
                lk = it.get("link") or it.get("website") or ""
                if lk and valid(lk):
                    tt = re.split(r"[|\-\–\—:]", it.get("title", ""))[0].strip()
                    raw.append({"Business Name": tt if 2 < len(tt) < 65 else root(lk), "Website": f"{urlparse(lk).scheme}://{urlparse(lk).netloc}", "Phone": verify_phone(it.get("snippet") or it.get("phoneNumber") or ""), "Location": it.get("address") or location})

    if errors and not raw:
        st.error(f"Serper API Response: {', '.join(errors)}")

    ded, seen = dict(), set()
    for it in raw:
        d = root(it["Website"])
        nk = re.sub(r"[^a-z0-9]", "", it["Business Name"].lower())
        if d and d not in ded and (not nk or nk not in seen):
            ded[d] = it
            if nk:
                seen.add(nk)
    return list(ded.values()), len(queries)
