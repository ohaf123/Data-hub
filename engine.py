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
from enricher import verify_phone, enrich_batch

SERPER_API_KEY = st.secrets.get("SERPER_API_KEY", "").strip()
GEMINI_API_KEY = st.secrets.get("GEMINI_API_KEY", "").strip()

GEMINI_URL = "https://generativelanguage." + "googleapis.com" + "/v1beta/models/gemini-2.5-flash:generateContent"
SERPER_SEARCH_URL = "https://google." + "serper.dev" + "/search"
SERPER_PLACES_URL = "https://google." + "serper.dev" + "/places"

BAD_DOMAINS = {
    "yelp.com", "yellowpages.com", "bbb.org", "mapquest.com", "facebook.com", "linkedin.com",
    "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com", "indeed.com",
    "glassdoor.com", "chamberofcommerce.com", "dnb.com", "zoominfo.com", "crunchbase.com",
    "wikipedia.org", "reddit.com", "healthgrades.com", "zocdoc.com", "vitals.com", "webmd.com",
    "angi.com", "homeadvisor.com", "thumbtack.com", "houzz.com", "nextdoor.com", "manta.com",
    "care.com", "caring.com", "seniorly.com", "aplaceformom.com", "sharecare.com"
}

def root_domain(u):
    try:
        n = urlparse(u).netloc.lower().strip()
        return n[4:] if n.startswith("www.") else n
    except Exception:
        return ""

def is_valid_site(u):
    d = root_domain(u)
    return bool(d and "." in d and not d.endswith((".gov", ".edu")) and not any(b == d or d.endswith("." + b) for b in BAD_DOMAINS))

def ai_generate_queries(industry, location, count=20):
    if GEMINI_API_KEY:
        try:
            prompt = (
                f"Generate {count} distinct Google search queries to find official websites of {industry} businesses across different major cities and sub-niches in {location}, USA. "
                f"Return ONLY a JSON array of strings, no markdown."
            )
            r = requests.post(
                f"{GEMINI_URL}?key={GEMINI_API_KEY}",
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=12,
            ).json()
            text = r["candidates"][0]["content"]["parts"][0]["text"].strip()
            text = re.sub(r"^```json|```$", "", text, flags=re.MULTILINE).strip()
            queries = json.loads(text)
            if isinstance(queries, list) and queries:
                return queries[:count]
        except Exception:
            pass

    loc_low = location.strip().lower()
    cities = [location.strip()]
    if loc_low in STATE_HUBS:
        cities = STATE_HUBS[loc_low][1][:12]
    else:
        for _, (code, hubs) in STATE_HUBS.items():
            if loc_low == code.lower():
                cities = hubs[:12]
                break
    return [f'{industry} in {c} official website' for c in cities] + [f'"{industry}" "{c}" contact' for c in cities[:8]]

def search_serper_web(query):
    out = list()
    if not SERPER_API_KEY:
        return out
    try:
        r = requests.post(
            SERPER_SEARCH_URL,
            headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
            json={"q": query, "gl": "us", "hl": "en", "num": 100},
            timeout=12,
        ).json()
        for item in r.get("organic", list()):
            link = item.get("link", "")
            if is_valid_site(link):
                title = re.split(r"[|\-\–\—:]", item.get("title", ""))[0].strip()
                out.append({
                    "Business Name": title if 2 < len(title) < 65 else root_domain(link),
                    "Website": f"{urlparse(link).scheme}://{urlparse(link).netloc}",
                    "Phone": verify_phone(item.get("snippet", "")),
                    "Location": query,
                })
    except Exception:
        pass
    return out

def search_serper_maps(query):
    out = list()
    if not SERPER_API_KEY:
        return out
    try:
        r = requests.post(
            SERPER_PLACES_URL,
            headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
            json={"q": query, "gl": "us", "hl": "en"},
            timeout=12,
        ).json()
        for item in r.get("places", list()):
            site = item.get("website", "")
            if site and is_valid_site(site):
                out.append({
                    "Business Name": item.get("title", "").strip(),
                    "Website": f"{urlparse(site).scheme}://{urlparse(site).netloc}",
                    "Phone": verify_phone(item.get("phoneNumber", "")),
                    "Location": item.get("address", ""),
                })
    except Exception:
        pass
    return out

def search_ddgs_fallback(query, idx):
    out = list()
    bks = ["auto", "html", "lite"]
    try:
        time.sleep(random.uniform(0.1, 0.25))
        with DDGS() as d:
            for r in d.text(query, region="us-en", backend=bks[idx % 3], max_results=45):
                h = r.get("href", "")
                if is_valid_site(h):
                    tt = re.split(r"[|\-\–\—:]", r.get("title", ""))[0].strip()
                    out.append({
                        "Business Name": tt if 2 < len(tt) < 65 else root_domain(h),
                        "Website": f"{urlparse(h).scheme}://{urlparse(h).netloc}",
                        "Phone": verify_phone(r.get("body", "")),
                        "Location": query,
                    })
    except Exception:
        pass
    return out

def discover_businesses(industry, location):
    queries = ai_generate_queries(industry, location, count=20)
    raw = list()
    with ThreadPoolExecutor(max_workers=20) as pool:
        futs = list()
        for idx, q in enumerate(queries):
            if SERPER_API_KEY:
                futs.append(pool.submit(search_serper_web, q))
                futs.append(pool.submit(search_serper_maps, q))
            futs.append(pool.submit(search_ddgs_fallback, q, idx))
        for f in as_completed(futs):
            raw.extend(f.result())

    ded, seen_names = dict(), set()
    for it in raw:
        d = root_domain(it["Website"])
        nkey = re.sub(r"[^a-z0-9]", "", it["Business Name"].lower())
        if not d or d in ded or (nkey and nkey in seen_names):
            continue
        ded[d] = it
        if nkey:
            seen_names.add(nkey)
    return list(ded.values()), len(queries)
