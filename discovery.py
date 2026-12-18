import json
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
import requests
import streamlit as st
from bs4 import BeautifulSoup
from ddgs import DDGS
from states import STATE_HUBS
from industries import resolve_industry_categories
from storage import root_domain
from verifier import verify_phone

_raw_serper = str(st.secrets.get("SERPER_API_KEY", "")).strip()
SERPER_KEY = "" if (not _raw_serper or _raw_serper.startswith(("paste_", "your_"))) else _raw_serper

WEB_URL = "https://" + "google.serper.dev" + "/search"
MAP_URL = "https://" + "google.serper.dev" + "/places"
GEO_URL = "https://" + "nominatim.openstreetmap.org" + "/search"
OSM_URL = "https://" + "overpass-api.de" + "/api/interpreter"
NPI_URL = "https://" + "npiregistry.cms.hhs.gov" + "/api/"
CC_URL = "https://" + "index.commoncrawl.org" + "/CC-MAIN-2025-51-index"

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

def fetch_common_crawl(categories, location_label, limit=600):
    out = list()
    stems = [re.sub(r"[^a-zA-Z0-9]", "", c.split()[0].lower()) for c in categories[:3] if len(c.split()[0]) >= 3]
    for stem in dict.fromkeys(stems):
        try:
            r = requests.get(
                CC_URL,
                params={"url": f"*.com/*{stem}*", "output": "json", "limit": limit // max(len(stems), 1), "filter": "status:200"},
                headers=HEADERS,
                timeout=12,
            )
            if r.status_code != 200:
                continue
            for line in r.text.splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                raw_url = rec.get("url", "")
                if raw_url and is_valid_site(raw_url):
                    dom = root_domain(raw_url)
                    clean_name = dom.split(".")[0].replace("-", " ").title()
                    out.append({"Business Name": clean_name, "Website": f"https://{dom}", "Phone": "", "Location": location_label})
        except Exception:
            continue
    return out

def fetch_city_bbox_osm(categories, city):
    out = list()
    if any(city.startswith(p) for p in ("North ", "South ", "East ", "West ", "Downtown ")):
        return out
    stems = [re.sub(r"[^a-zA-Z0-9]", "", c.split()[0].lower()) for c in categories[:4] if len(c.split()[0]) >= 3]
    stems = [w[:-1] if w.endswith("s") and len(w) > 4 else w for w in stems]
    kw = "|".join(dict.fromkeys(stems))[:60]
    if not kw:
        return out
    try:
        g = requests.get(GEO_URL, params={"q": city, "format": "json", "limit": 1, "countrycodes": "us"}, headers=HEADERS, timeout=7).json()
        if not g:
            return out
        s, n, w, e = g[0]["boundingbox"]
        q = f'[out:json][timeout:15];(nwr["name"~"{kw}",i]["website"]({s},{w},{n},{e});nwr["shop"~"{kw}",i]["website"]({s},{w},{n},{e});nwr["craft"~"{kw}",i]["website"]({s},{w},{n},{e});nwr["office"~"{kw}",i]["website"]({s},{w},{n},{e});nwr["amenity"~"{kw}",i]["website"]({s},{w},{n},{e});nwr["healthcare"~"{kw}",i]["website"]({s},{w},{n},{e}););out center 500;'
        r = requests.post(OSM_URL, data={"data": q}, headers=HEADERS, timeout=16).json()
        for el in r.get("elements", list()):
            t = el.get("tags", dict())
            nm = t.get("name", "").strip()
            st_url = (t.get("website") or t.get("contact:website") or "").strip()
            if nm and st_url:
                st_url = st_url if st_url.startswith("http") else "https://" + st_url
                if is_valid_site(st_url):
                    out.append({"Business Name": nm, "Website": f"{urlparse(st_url).scheme}://{urlparse(st_url).netloc}", "Phone": verify_phone(t.get("phone") or t.get("contact:phone") or ""), "Location": city})
    except Exception:
        pass
    return out

def spider_directory_page(dir_url, city_label):
    out = list()
    try:
        r = requests.get(dir_url, headers=HEADERS, timeout=6)
        if r.status_code != 200:
            return out
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = urljoin(dir_url, a["href"].strip())
            txt = a.get_text(" ", strip=True)
            if href.startswith("http") and is_valid_site(href) and 2 < len(txt) < 65:
                out.append({"Business Name": txt, "Website": f"{urlparse(href).scheme}://{urlparse(href).netloc}", "Phone": "", "Location": city_label})
    except Exception:
        pass
    return out

def hit_serper_or_web(q, city_label, idx, deep_places=True):
    out = list()
    if SERPER_KEY:
        hdrs = {"X-API-KEY": SERPER_KEY, "Content-Type": "application/json"}
        try:
            r = requests.post(WEB_URL, headers=hdrs, json={"q": q, "gl": "us", "hl": "en", "num": 20}, timeout=10).json()
            for it in r.get("organic", list()):
                lk = it.get("link", "")
                if lk and is_valid_site(lk):
                    tt = re.split(r"[|\-\–\—:]", it.get("title", ""))[0].strip()
                    out.append({"Business Name": tt if 2 < len(tt) < 65 else root_domain(lk), "Website": f"{urlparse(lk).scheme}://{urlparse(lk).netloc}", "Phone": verify_phone(it.get("snippet", "")), "Location": city_label})
            pages = [1, 2] if deep_places else [1]
            for pg in pages:
                pl = {"q": q, "gl": "us", "hl": "en"} if pg == 1 else {"q": q, "gl": "us", "hl": "en", "page": pg}
                rm = requests.post(MAP_URL, headers=hdrs, json=pl, timeout=10).json()
                for it in rm.get("places", list()):
                    ws = it.get("website", "")
                    if ws and is_valid_site(ws):
                        out.append({"Business Name": it.get("title", "").strip(), "Website": f"{urlparse(ws).scheme}://{urlparse(ws).netloc}", "Phone": verify_phone(it.get("phoneNumber", "")), "Location": it.get("address") or city_label})
        except Exception:
            pass
    else:
        bks = ["auto", "html", "lite"]
        try:
            time.sleep(random.uniform(0.1, 0.25))
            with DDGS() as d:
                for r in d.text(q, region="us-en", backend=bks[idx % 3], max_results=40):
                    h = r.get("href", "")
                    if is_valid_site(h):
                        tt = re.split(r"[|\-\–\—:]", r.get("title", ""))[0].strip()
                        out.append({"Business Name": tt if 2 < len(tt) < 65 else root_domain(h), "Website": f"{urlparse(h).scheme}://{urlparse(h).netloc}", "Phone": verify_phone(r.get("body", "")), "Location": city_label})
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
    categories = resolve_industry_categories(industry)
    q_pairs = [(f"{categories[i % len(categories)]} in {c}", c) for i, c in enumerate(cities[:16])]
    raw = list()

    with ThreadPoolExecutor(max_workers=30) as pool:
        futs = [pool.submit(fetch_common_crawl, categories, location, 600)]
        futs.append(pool.submit(fetch_npi_supplement, industry, state_code, cities))
        for c in cities[:14]:
            futs.append(pool.submit(fetch_city_bbox_osm, categories, c))
        for idx, (q, city_label) in enumerate(q_pairs):
            futs.append(pool.submit(hit_serper_or_web, q, city_label, idx, deep_places))
        for f in as_completed(futs):
            raw.extend(f.result())

    dir_candidates = [r["Website"] for r in raw if any(k in r["Website"].lower() for k in ("chamber", "directory", "association", "members"))][:8]
    if dir_candidates:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for res in pool.map(lambda u: spider_directory_page(u, location), dir_candidates):
                raw.extend(res)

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
    return ordered, state_code, len(q_pairs), list()

