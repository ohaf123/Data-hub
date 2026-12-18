import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
import requests
import streamlit as st
from enricher import verify_phone, enrich_batch

SERPER_API_KEY = st.secrets.get("SERPER_API_KEY", "")
GEMINI_API_KEY = st.secrets.get("GEMINI_API_KEY", "")

BAD_DOMAINS = {
    "yelp.com", "yellowpages.com", "bbb.org", "mapquest.com", "facebook.com", "linkedin.com",
    "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com", "indeed.com",
    "glassdoor.com", "chamberofcommerce.com", "dnb.com", "zoominfo.com", "crunchbase.com",
    "wikipedia.org", "reddit.com", "healthgrades.com", "zocdoc.com", "vitals.com", "webmd.com",
    "angi.com", "homeadvisor.com", "thumbtack.com", "houzz.com", "nextdoor.com", "manta.com"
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
            url = f"https://googleapis.com{GEMINI_API_KEY}"
            prompt = (
                f"Generate {count} distinct Google search queries to find official websites of {industry} businesses across different major cities and sub-niches in {location}, USA. "
                f"Return ONLY a JSON array of strings, no markdown."
            )
            r = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=10).json()
            text = r["candidates"][0]["content"]["parts"][0]["text"].strip()
            text = re.sub(r"^```json|```$", "", text, flags=re.MULTILINE).strip()
            queries = json.loads(text)
            if isinstance(queries, list) and queries:
                return queries[:count]
        except Exception:
            pass
    return [
        f'"{industry}" "{location}" contact',
        f"{industry} companies in {location}",
        f"best {industry} {location} official website",
        f"{industry} services {location} phone email",
    ]

def search_serper_web(query):
    out = list()
    if not SERPER_API_KEY:
        return out
    try:
        r = requests.post(
            "https://serper.dev",
            headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
            json={"q": query, "gl": "us", "hl": "en", "num": 100},
            timeout=10,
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
            "https://serper.dev",
            headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
            json={"q": query, "gl": "us", "hl": "en"},
            timeout=10,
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

def discover_businesses(industry, location):
    queries = ai_generate_queries(industry, location, count=15)
    raw = list()
    with ThreadPoolExecutor(max_workers=20) as pool:
        futs = list()
        for q in queries:
            futs.append(pool.submit(search_serper_web, q))
            futs.append(pool.submit(search_serper_maps, q))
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
