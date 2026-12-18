import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
import requests
import streamlit as st
from states import STATE_HUBS
from storage import root_domain
from verifier import verify_phone

SERPER_KEY = str(st.secrets.get("SERPER_API_KEY", "")).strip()
GEMINI_KEY = str(st.secrets.get("GEMINI_API_KEY", "")).strip()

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

def expand_queries(industry, location, cities):
    base_queries = list()
    if GEMINI_KEY:
        try:
            prompt = (
                f"Generate 12 distinct commercial sub-niche keywords related to '{industry}' in the USA "
                f"(for example, for 'IT' return ['managed IT services', 'cybersecurity firm', 'software development company', ...]). "
                f"Return ONLY a JSON array of strings."
            )
            r = requests.post(
                f"{GEMINI_URL}?key={GEMINI_KEY}",
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=8,
            ).json()
            txt = r["candidates"][0]["content"]["parts"][0]["text"].strip()
            txt = re.sub(r"^```json|```$", "", txt, flags=re.MULTILINE).strip()
            niches = json.loads(txt)
            if isinstance(niches, list) and niches:
                for idx, city in enumerate(cities[:18]):
                    niche = niches[idx % len(niches)]
                    base_queries.append((f"{niche} in {city}", city))
                    base_queries.append((f"{industry} in {city}", city))
        except Exception:
            pass

    if not base_queries:
        angles = [industry, f"{industry} services", f"{industry} company"]
        for city in cities[:18]:
            for a in angles:
                base_queries.append((f"{a} in {city}", city))

    seen_q, final_q = set(), list()
    for q, city in base_queries:
        ql = q.lower()
        if ql not in seen_q:
            seen_q.add(ql)
            final_q.append((q, city))
    return final_q[:45]

def hit_serper_web(q, city_label):
    out = list()
    if not SERPER_KEY:
        return out, "Missing Serper Key"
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
    except Exception as e:
        return out, str(e)
    return out, ""

def hit_serper_places(q, city_label, page=1):
    out = list()
    if not SERPER_KEY:
        return out, "Missing Serper Key"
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
    except Exception as e:
        return out, str(e)
    return out, ""

def fetch_osm_supplement(industry, is_state, state_code, fallback_loc):
    out = list()
    kw = re.sub(r"[^a-zA-Z0-9]", "", industry.split()[0])
    if len(kw) < 3:
        return out
    try:
        area = f'area["ISO3166-2"="US-{state_code}"]->.a;' if (is_state and state_code) else f'area["name"="{fallback_loc.split(",")[0].strip()}"]->.a;'
        q = f'[out:json][timeout:20];{area}(nwr["name"~"{kw}",i]["website"](area.a);nwr["shop"~"{kw}",i]["website"](area.a);nwr["craft"~"{kw}",i]["website"](area.a);nwr["office"~"{kw}",i]["website"](area.a);nwr["healthcare"~"{kw}",i]["website"](area.a););out center 2500;'
        r = requests.post(OSM_URL, data={"data": q}, headers=HEADERS, timeout=22).json()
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
    for c in clean_cities[:12]:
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
    q_pairs = expand_queries(industry, location, cities)
    raw = list()
    errors = set()

    with ThreadPoolExecutor(max_workers=35) as pool:
        futs = list()
        for q, city_label in q_pairs:
            futs.append(pool.submit(hit_serper_web, q, city_label))
            futs.append(pool.submit(hit_serper_places, q, city_label, 1))
            if deep_places:
                futs.append(pool.submit(hit_serper_places, q, city_label, 2))
                futs.append(pool.submit(hit_serper_places, q, city_label, 3))

        osm_fut = pool.submit(fetch_osm_supplement, industry, is_state, state_code, location)
        npi_fut = pool.submit(fetch_npi_supplement, industry, state_code, cities)

        for f in as_completed(futs):
            items, err = f.result()
            if err:
                errors.add(err)
            raw.extend(items)

        raw.extend(osm_fut.result())
        raw.extend(npi_fut.result())

    if errors and not raw:
        preview = f"{SERPER_KEY[:6]}..." if len(SERPER_KEY) > 6 else "EMPTY"
        st.error(f"API Notice: {', '.join(errors)} (Key loaded: {preview})")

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

