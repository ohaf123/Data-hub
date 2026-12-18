import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
import requests
from ddgs import DDGS
from states import STATE_HUBS
from enricher import verify_phone, enrich_batch

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"}
MAP_URL = "https://overpass-api." + "de/api/interpreter"
NPI_URL = "https://npiregistry.cms." + "hhs.gov/api/"

BAD_DOMAINS = {
    "yelp.com", "yellowpages.com", "bbb.org", "mapquest.com", "facebook.com", "linkedin.com",
    "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com", "indeed.com",
    "glassdoor.com", "chamberofcommerce.com", "dnb.com", "zoominfo.com", "crunchbase.com",
    "wikipedia.org", "reddit.com", "healthgrades.com", "zocdoc.com", "vitals.com", "webmd.com",
    "npidb.org", "angi.com", "homeadvisor.com", "thumbtack.com", "houzz.com", "porch.com",
    "nextdoor.com", "manta.com", "superpages.com", "whitepages.com", "alignable.com",
    "birdeye.com", "expertise.com", "clutch.co", "g2.com", "capterra.com", "trustpilot.com"
}

AI_NICHE_MAP = {
    "it": ["IT services", "managed IT", "software", "cybersecurity", "cloud consulting", "tech support"],
    "tech": ["technology", "SaaS", "software", "IT consulting", "digital"],
    "marketing": ["marketing", "SEO", "advertising", "branding", "social media", "PR"],
    "real estate": ["real estate", "realtor", "property management", "realty"],
    "construction": ["contractor", "construction", "builder", "remodeling", "roofing", "plumbing"],
    "dental": ["dental", "dentist", "orthodontist", "dentistry"],
    "health": ["health", "medical", "clinic", "healthcare", "therapy", "nursing"],
    "legal": ["law", "attorney", "lawyer", "legal"],
    "finance": ["accounting", "CPA", "wealth management", "financial", "bookkeeping"],
}

STOP_WORDS = {"company", "companies", "service", "services", "agency", "agencies", "firm", "firms", "business", "businesses", "shop", "shops", "store", "stores", "in", "near", "best", "top"}
HEALTH_KW = {"health", "medical", "clinic", "dental", "dentist", "hospital", "nursing", "home care", "therapy", "chiropractic", "pharmacy", "doctor", "physician", "rehab", "orthodontic"}

def root_domain(u):
    try:
        n = urlparse(u).netloc.lower().strip()
        return n[4:] if n.startswith("www.") else n
    except Exception:
        return ""

def is_valid_site(u):
    d = root_domain(u)
    return bool(d and "." in d and not d.endswith((".gov", ".edu")) and not any(b == d or d.endswith("." + b) for b in BAD_DOMAINS))

def expand_keyword(ind):
    words = [w for w in re.split(r"\W+", ind.lower().strip()) if w and w not in STOP_WORDS]
    core = " ".join(words) if words else ind.strip().lower()
    if core in AI_NICHE_MAP:
        return AI_NICHE_MAP[core]
    stem = core[:-3] if core.endswith("ing") and len(core) > 5 else (core[:-1] if core.endswith("s") and len(core) > 4 else core)
    return list(dict.fromkeys([core, stem, f"{core} company", f"{core} services", f"{core} contractor"]))

def expand_locations(loc):
    c = loc.strip().lower()
    if c in STATE_HUBS:
        return STATE_HUBS[c]
    for _, (code, hubs) in STATE_HUBS.items():
        if c == code.lower():
            return code, hubs
    p = [x.strip() for x in loc.split(",")]
    state_code = p[1].upper() if len(p) == 2 and len(p[1]) == 2 else ""
    return state_code, [loc.strip()]

def fetch_statewide_osm(terms, state_code, fallback_loc, limit=15000):
    out = list()
    stems = [re.sub(r"[^a-zA-Z0-9]", "", t) for t in terms[:3] if len(t) >= 3]
    kw = "|".join(dict.fromkeys(stems))[:70]
    if not kw:
        return out
    try:
        if state_code:
            area_block = f'area["ISO3166-2"="US-{state_code}"]->.searchArea;'
            filter_area = "(area.searchArea)"
        else:
            area_block = f'area["name"="{fallback_loc.split(",")[0].strip()}"]->.searchArea;'
            filter_area = "(area.searchArea)"

        q = f"""
        [out:json][timeout:45];
        {area_block}
        (
          nwr["name"~"{kw}",i]{filter_area};
          nwr["shop"~"{kw}",i]{filter_area};
          nwr["craft"~"{kw}",i]{filter_area};
          nwr["office"~"{kw}",i]{filter_area};
          nwr["amenity"~"{kw}",i]{filter_area};
          nwr["healthcare"~"{kw}",i]{filter_area};
        );
        out center {limit};
        """
        r = requests.post(MAP_URL, data={"data": q}, headers=HEADERS, timeout=50).json()
        for el in r.get("elements", list()):
            t = el.get("tags", dict())
            nm = t.get("name", "").strip()
            if not nm:
                continue
            st = (t.get("website") or t.get("contact:website") or "").strip()
            ph = verify_phone(t.get("phone") or t.get("contact:phone") or "")
            city_tag = t.get("addr:city") or fallback_loc
            site_clean = ""
            if st:
                st = st if st.startswith("http") else "https://" + st
                if is_valid_site(st):
                    site_clean = f"{urlparse(st).scheme}://{urlparse(st).netloc}"
            if site_clean or ph:
                out.append({"Business Name": nm, "Website": site_clean, "Phone": ph, "Location": f"{city_tag}, {state_code}" if state_code and state_code not in str(city_tag) else str(city_tag)})
    except Exception:
        pass
    return out

def fetch_npi_bulk(ind, state_code, cities):
    out = list()
    if not any(k in ind.lower() for k in HEALTH_KW):
        return out
    def pull_city(c):
        res = list()
        for skip in (0, 200, 400):
            p = {"version": "2.1", "enumeration_type": "NPI-2", "taxonomy_description": ind, "city": c.split(",")[0].strip(), "limit": 200, "skip": skip}
            if state_code:
                p["state"] = state_code
            try:
                r = requests.get(NPI_URL, params=p, headers=HEADERS, timeout=10).json()
                items = r.get("results", list())
                if not items:
                    break
                for it in items:
                    org = it.get("basic", dict()).get("organization_name", "").strip()
                    ad = it.get("addresses", list())
                    ph = verify_phone(ad[0].get("telephone_number", "")) if ad else ""
                    if org:
                        res.append({"Business Name": org.title(), "Website": "", "Phone": ph, "Location": c})
            except Exception:
                break
        return res

    with ThreadPoolExecutor(max_workers=10) as pool:
        for batch in pool.map(pull_city, cities[:15]):
            out.extend(batch)
    return out

def fetch_web_hub(terms, city):
    out = list()
    qs = [f'"{terms[0]}" "{city}" contact', f'{terms[0]} {city} official website', f'{terms[0]} {city} linkedin facebook']
    bks = ["auto", "html", "lite"]
    for i, q in enumerate(qs):
        try:
            time.sleep(random.uniform(0.1, 0.25))
            with DDGS() as d:
                for r in d.text(q, region="us-en", backend=bks[i % 3], max_results=50):
                    h = r.get("href", "")
                    if is_valid_site(h):
                        tt = re.split(r"[|\-\–\—:]", r.get("title", ""))[0].strip()
                        out.append({"Business Name": tt if 2 < len(tt) < 65 else root_domain(h), "Website": f"{urlparse(h).scheme}://{urlparse(h).netloc}", "Phone": verify_phone(r.get("body", "")), "Location": city})
        except Exception:
            continue
    return out

def discover_businesses(ind, loc):
    st_code, cities = expand_locations(loc)
    terms = expand_keyword(ind)
    raw = list()

    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = [
            pool.submit(fetch_statewide_osm, terms, st_code, loc, 15000),
            pool.submit(fetch_npi_bulk, ind, st_code, cities),
        ]
        for c in cities[:15]:
            futs.append(pool.submit(fetch_web_hub, terms, c))
        for f in as_completed(futs):
            raw.extend(f.result())

    ded, seen_names = dict(), set()
    for it in raw:
        d = root_domain(it["Website"])
        nkey = re.sub(r"[^a-z0-9]", "", it["Business Name"].lower())
        key = d if d else f"dir_{nkey}_{it['Location']}"
        if not key or key in ded or (nkey and nkey in seen_names):
            if d in ded and not ded[d]["Phone"] and it["Phone"]:
                ded[d]["Phone"] = it["Phone"]
            continue
        ded[key] = it
        if nkey:
            seen_names.add(nkey)

    ordered = sorted(ded.values(), key=lambda x: (0 if x["Website"] else 1))
    return ordered, len(cities)
