import re
from urllib.parse import urlparse
import requests
import streamlit as st
from states import STATE_HUBS
from enricher import verify_phone, enrich_batch

SERPER_KEY = next((str(v).strip() for k, v in st.secrets.items() if "SERPER" in k.upper() and str(v).strip()), "")
WEB_BATCH = "https://google." + "serper.dev" + "/search"
MAP_BATCH = "https://google." + "serper.dev" + "/places"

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
    return [f"{a} in {city}" for city in cities[:15] for a in angles][:40]

def discover_businesses(industry, location):
    if not SERPER_KEY:
        st.error("Serper API key not detected in Streamlit Secrets! Add SERPER_API_KEY in Settings -> Secrets.")
        return list(), 0

    queries = build_matrix(industry, location)
    hdrs = {"X-API-KEY": SERPER_KEY, "Content-Type": "application/json"}
    raw = list()

    # 1. Single Batch POST -> 40 Google Search queries x 100 results = up to 4,000 results in ~2s
    try:
        web_res = requests.post(WEB_BATCH, headers=hdrs, json=[{"q": q, "gl": "us", "num": 100} for q in queries], timeout=20).json()
        for block in (web_res if isinstance(web_res, list) else [web_res]):
            for it in block.get("organic", list()):
                lk = it.get("link", "")
                if valid(lk):
                    tt = re.split(r"[|\-\–\—:]", it.get("title", ""))[0].strip()
                    raw.append({"Business Name": tt if 2 < len(tt) < 65 else root(lk), "Website": f"{urlparse(lk).scheme}://{urlparse(lk).netloc}", "Phone": verify_phone(it.get("snippet", "")), "Location": location})
    except Exception as e:
        st.warning(f"Web batch notice: {e}")

    # 2. Single Batch POST -> 40 Google Maps Places queries = up to 800 local map results in ~2s
    try:
        map_res = requests.post(MAP_BATCH, headers=hdrs, json=[{"q": q, "gl": "us"} for q in queries], timeout=20).json()
        for block in (map_res if isinstance(map_res, list) else [map_res]):
            for it in block.get("places", list()):
                ws = it.get("website", "")
                if ws and valid(ws):
                    raw.append({"Business Name": it.get("title", "").strip(), "Website": f"{urlparse(ws).scheme}://{urlparse(ws).netloc}", "Phone": verify_phone(it.get("phoneNumber", "")), "Location": it.get("address", location)})
    except Exception:
        pass

    ded, seen = dict(), set()
    for it in raw:
        d = root(it["Website"])
        nk = re.sub(r"[^a-z0-9]", "", it["Business Name"].lower())
        if d and d not in ded and (not nk or nk not in seen):
            ded[d] = it
            if nk:
                seen.add(nk)
    return list(ded.values()), len(queries)
