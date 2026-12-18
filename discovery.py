import json
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
import requests
import streamlit as st
from ddgs import DDGS
from states import STATE_HUBS
from industries import resolve_industry_categories
from storage import root_domain
from verifier import verify_phone

_raw_serper = str(st.secrets.get("SERPER_API_KEY", "")).strip()
SERPER_KEY = "" if (not _raw_serper or _raw_serper.startswith("paste_")) else _raw_serper

_raw_gemini = str(st.secrets.get("GEMINI_API_KEY", "")).strip()
GEMINI_KEY = "" if (not _raw_gemini or _raw_gemini.startswith("paste_")) else _raw_gemini

WEB_URL = "https://google." + "serper.dev" + "/search"
MAP_URL = "https://google." + "serper.dev" + "/places"
GEMINI_URL = "https://generativelanguage." + "googleapis.com" + "/v1beta/models/gemini-2.5-flash:generateContent"
OSM_URL = "https://overpass-api." + "de" + "/api/interpreter"
NPI_URL = "https://npiregistry.cms." + "hhs.gov" + "/api/"

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"}

BAD_DOMAINS = {
    "yelp.com", "yellowpages.com", "bbb.org", "mapquest.com", "facebook.com", "linkedin.com",
    "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com", "indeed.com",
    "glassdoor.com", "chamberofcommerce.com", "dnb.com", "zoominfo.com", "crunchbase.com",
    "wikipedia.org", "reddit.com", "healthgrades.com", "zocdoc.com", "vitals.com", "webmd.com",
    "angi.com", "homeadvisor.com", "thumbtack.com", "houzz.com", "nextdoor.com", "manta.com",
    "care.com", "caring.com", "seniorly.com", "aplaceformom.com", "sharecare.com", "npidb.org"
}

HEALTH_KW = {"health", "healthcare", "medical", "clinic", "dental", "dentist", "hospital", "nursing", "home care", "home health", "therapy", "chiropractic", "pharmacy", "doctor", "physician", "rehab", "orthodontic", "hospice", "assisted", "care", "facility"}

def is_valid_site(u):
    d = root_domain(u)
    return bool(d and "." in d and not d.endswith((".gov", ".edu")) and not any(b == d or d.endswith("." + b) for b in BAD_DOMAINS))

def resolve_location(loc):
    c = loc.strip().lower()
    if c in STATE_HUBS:
        return True, STATE_HUBS[c][0], STATE_HUBS[c][1]
    for _, (code, hubs) in STATE_HUBS.items():
        if c == code.lower():
            return True, code, hubs
    base = loc.strip()
    p = [x.strip() for x in base.split(",")]
    st_code = p[1].upper() if len(p) == 2 and len(p[1]) == 2 else ""
    city = p[0]
    suf = f", {st_code}" if st_code else ""
    return False, st_code, [base, f"North {city}{suf}", f"South {city}{suf}", f"East {city}{suf}", f"West {city}{suf}", f"Downtown {city}{suf}"]

def expand_queries(industry, cities):
    categories = resolve_industry_categories(industry)
    if GEMINI_KEY:
        try:
            prompt = (
                f"Generate 12 distinct commercial sub-niche search phrases for '{industry}' in the USA. "
                f"Return ONLY a JSON array of strings."
            )
            r = requests.post(
                f"{GEMINI_URL}?key={GEMINI_KEY}",
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=8,
            ).json()
            txt = r["candidates"][0]["content"]["parts"][0]["text"].strip()
            txt = re.sub(r"^```json|```$", "", txt, flags=re.MULTILINE).strip()
            ai_cats = json.loads(txt)
            if isinstance(ai_cats, list) and ai_cats:
                categories = list(dict.fromkeys(categories + ai_cats))
        except Exception:
            pass

    pairs = list()
    seen = set()
    for idx, city in enumerate(cities[:18]):
        for offset in range(3):
            cat = categories[(idx + offset) % len(categories)]
            q = f"{cat} in {city}"
            if q.lower() not in seen:
                seen.add(q.lower())
                pairs.append((q, city))
    return pairs[:48], categories

def hit_serper_web(q, city_label):
    out = list()
    if not SERPER_KEY:
        return out, ""
    hdrs = {"X-API-KEY": SERPER_KEY, "Content-Type": "application/json"}
    try:
        r = requests.post(WEB_URL, headers=hdrs, json={"q": q, "gl": "us", "hl": "en", "num": 20}, timeout=12)
        data = r.json()
        if r.status_code != 200:
            return out, data.get("message", f"HTTP {r.status_code}")
        for it in data.get("organic", list()):
            lk = it.get("link", "")
            if lk and is_valid_site(lk):
                tt = re.split(r"[|\-\–\—:]", it.get("title", ""))[0].strip()
                out.append({
                    "Business Name": tt if 2 < len(tt) < 65 else root_domain(lk),
                    "Website": f"{urlparse(lk).scheme}://{urlparse(lk).netloc}",
                    "Phone": verify_phone(it.get("snippet", "")),
                    "Location": city_label,
                })
    except Exception:
        pass
    return out, ""

def hit_serper_places(q, city_label, page=1):
    out = list()
    if not SERPER_KEY:
        return out, ""
    hdrs = {"X-API-KEY": SERPER_KEY, "Content-Type": "application/json"}
    payload = {"q": q, "gl": "us", "hl": "en"}
    if page > 1:
        payload["page"] = page
    try:
        r = requests.post(MAP_URL, headers=hdrs, json=payload, timeout=12)
        data = r.json()
        if r.status_code != 200:
            return out, data.get("message", f"HTTP {r.status_code}")
        for it in data.get("places", list()):
            ws = it.get("website", "")
            if ws and is_valid_site(ws):
                out.append({
                    "Business Name": it.get("title", "").strip(),
                    "Website": f"{urlparse(ws).scheme}://{urlparse(ws).netloc}",
                    "Phone": verify_phone(it.get("phoneNumber", "")),
                    "Location": it.get("address") or city_label,
                })
    except Exception:
        pass
    return out, ""

def hit_ddgs_web(q, city_label, idx):
    out = list()
    bks = ["auto", "html", "lite"]
    try:
        time.sleep(random.uniform(0.1, 0.25))
        with DDGS() as d:
            for r in d.text(q, region="us-en", backend=bks[idx % 3], max_results=45):
                h = r.get("href", "")
                if is_valid_site(h):
                    tt = re.split(r"[|\-\–\—:]", r.get("title", ""))[0].strip()
                    out.append({
                        "Business Name": tt if 2 < len(tt) < 65 else root_domain(h),
                        "Website": f"{urlparse(h).scheme}://{urlparse(h).netloc}",
                        "Phone": verify_phone(r.get("body", "")),
                        "Location": city_label,
                    })
    except Exception:
        pass
    return out

def fetch_osm_supplement(categories, is_state, state_code, fallback_loc):
    out = list()
    stems = [re.sub(r"[^a-zA-Z0-9]", "", c.split()[0]) for c in categories[:4] if len(c.split()[0]) >= 3]
    kw = "|".join(dict.fromkeys(stems))[:65]
    if not kw:
        return out
    try:
        area = f'area["ISO3166-2"="US-{state_code}"]->.a;' if (is_state and state_code) else f'area["name"="{fallback_loc.split(",")[0].strip()}"]->.a;'
        q = f'[out:json][timeout:22];{area}(nwr["name"~"{kw}",i]["website"](area.a);nwr["shop"~"{kw}",i]["website"](area.a);nwr["craft"~"{kw}",i]["website"](area.a);nwr["office"~"{kw}",i]["website"](area.a);nwr["healthcare"~"{kw}",i]["website"](area.a););out center 3500;'
        r = requests.post(OSM_URL, data={"data": q}, headers=HEADERS, timeout=25).json()
        for el in r.get("elements", list()):
            t = el.get("tags", dict())
            nm = t.get("name", "").strip()
            st = (t.get("website") or t.get("contact:website") or "").strip()
            if nm and st:
                st = st if st.startswith("http") else "https://" + st
                if is_valid_site(st):
                    ct = t.get("addr:city") or fallback_loc
                    out.append({
                        "Business Name": nm,
                        "Website": f"{urlparse(st).scheme}://{urlparse(st).netloc}",
                        "Phone": verify_phone(t.get("phone") or t.get("contact:phone") or ""),
                        "Location": f"{ct}, {state_code}" if state_code and state_code not in str(ct) else str(ct),
                    })
    except Exception:
        pass
    return out

def fetch_npi_supplement(industry, state_code, cities):
    out = list()
    if not any(k in industry.lower() for k in HEALTH_KW):
        return out
    clean_cities = [c for c in cities if not any(c.startswith(p) for p in ("North ", "South ", "East ", "West ", "Downtown "))]
    for c in clean_cities[:14]:
        p = {"version": "2.1", "enumeration_type": "NPI-2", "taxonomy_description": industry, "city": c.split(",")[0].strip(), "limit": 100}
        if state_code:
            p["state"] = state_code
        try:
            r = requests.get(NPI_URL, params=p, headers=HEADERS, timeout=8).json()
            for it in r.get("results", list()):
                org = it.get("basic", dict()).get("organization_name", "").strip()
                ad = it.get("addresses", list())
                ph = verify_phone(ad[0].get("telephone_number", "")) if ad else ""
                if org:
                    out.append({"Business Name": org.title(), "Website": "", "Phone": ph, "Location": c})
        except Exception:
            continue
    return out

def run_full_discovery(industry, location, deep_places=True):
    is_state, state_code, cities = resolve_location(location)
    q_pairs, categories = expand_queries(industry, cities)
    raw = list()
    errors = set()

    with ThreadPoolExecutor(max_workers=35) as pool:
        futs = list()
        for idx, (q, city_label) in enumerate(q_pairs):
            if SERPER_KEY:
                futs.append(pool.submit(hit_serper_web, q, city_label))
                futs.append(pool.submit(hit_serper_places, q, city_label, 1))
                if deep_places:
                    futs.append(pool.submit(hit_serper_places, q, city_label, 2))
                    futs.append(pool.submit(hit_serper_places, q, city_label, 3))
            else:
                futs.append(pool.submit(hit_ddgs_web, q, city_label, idx))

        osm_fut = pool.submit(fetch_osm_supplement, categories, is_state, state_code, location)
        npi_fut = pool.submit(fetch_npi_supplement, industry, state_code, cities)

        for f in as_completed(futs):
            res = f.result()
            if isinstance(res, tuple):
                items, err = res
                if err:
                    errors.add(err)
                raw.extend(items)
            else:
                raw.extend(res)

        raw.extend(osm_fut.result())
        raw.extend(npi_fut.result())

    if errors and not raw:
        st.warning(f"Serper API Notice: {', '.join(errors)} — automatically using OpenStreetMap, NPI & Web engines.")

    ded, seen_names = dict(), set()
    for it in raw:
        d = root_domain(it["Website"])
        nk = re.sub(r"[^a-z0-9]", "", it["Business Name"].lower())
        key = d if d else f"npi_{nk}_{it['Location']}"
        if not key or key in ded or (nk and nk in seen_names):
            if d in ded and not ded[d]["Phone"] and it["Phone"]:
                ded[d]["Phone"] = it["Phone"]
            continue
        ded[key] = it
        if nk:
            seen_names.add(nk)

    ordered = sorted(ded.values(), key=lambda x: (0 if x["Website"] else 1))
    return ordered, state_code, len(q_pairs), list(errors)

