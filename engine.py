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
GEO_URL = "https://nominatim." + "openstreetmap.org/search"
MAP_URL = "https://overpass-api." + "de/api/interpreter"
NPI_URL = "https://npiregistry.cms." + "hhs.gov/api/"

BAD_DOMAINS = {
    "yelp.com", "yellowpages.com", "bbb.org", "mapquest.com", "facebook.com", "linkedin.com",
    "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com", "indeed.com",
    "glassdoor.com", "chamberofcommerce.com", "dnb.com", "zoominfo.com", "crunchbase.com",
    "wikipedia.org", "reddit.com", "healthgrades.com", "zocdoc.com", "vitals.com", "webmd.com",
    "npidb.org", "angi.com", "homeadvisor.com", "thumbtack.com", "houzz.com", "porch.com",
    "nextdoor.com", "manta.com", "superpages.com", "whitepages.com", "alignable.com",
    "birdeye.com", "expertise.com", "clutch.co", "g2.com", "capterra.com", "trustpilot.com",
    "sharecare.com", "care.com", "caring.com", "seniorly.com", "aplaceformom.com"
}

AI_NICHE_MAP = {
    "it": ["IT services", "managed IT provider", "software development", "cybersecurity", "cloud consulting", "IT support"],
    "tech": ["technology", "SaaS", "software agency", "IT consulting", "tech startup"],
    "marketing": ["digital marketing", "SEO agency", "advertising agency", "branding studio", "social media agency", "PR firm"],
    "real estate": ["real estate", "realtor", "property management", "commercial real estate", "realty"],
    "construction": ["general contractor", "construction", "home builder", "remodeling", "commercial construction"],
    "dental": ["dental", "dentist", "orthodontist", "cosmetic dentistry", "oral surgery"],
    "health": ["home health", "medical clinic", "healthcare", "physical therapy", "urgent care"],
    "legal": ["law firm", "attorney", "lawyer", "legal services", "litigation"],
    "finance": ["accounting", "CPA", "wealth management", "financial advisor", "bookkeeping"],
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
    return list(dict.fromkeys([core, stem, f"{core} company", f"{core} services", f"{core} contractor", f"{core} agency"]))

def expand_locations(loc):
    c = loc.strip().lower()
    if c in STATE_HUBS:
        return STATE_HUBS[c]
    for _, (code, hubs) in STATE_HUBS.items():
        if c == code.lower():
            return code, hubs
    base = loc.strip()
    p = [x.strip() for x in base.split(",")]
    state_code = p[1].upper() if len(p) == 2 and len(p[1]) == 2 else ""
    city_name = p[0]
    suffix = f", {state_code}" if state_code else ""
    quadrants = [
        base,
        f"North {city_name}{suffix}",
        f"South {city_name}{suffix}",
        f"East {city_name}{suffix}",
        f"West {city_name}{suffix}",
        f"Downtown {city_name}{suffix}",
    ]
    return state_code, quadrants

def fetch_osm(terms, city, limit=1000):
    out = list()
    if any(city.startswith(prefix) for prefix in ("North ", "South ", "East ", "West ", "Downtown ")):
        return out
    try:
        g = requests.get(GEO_URL, params={"q": city, "format": "json", "limit": 1, "countrycodes": "us"}, headers=HEADERS, timeout=8).json()
        if not g:
            return out
        s, n, w, e = g[0]["boundingbox"]
        stems = [re.sub(r"[^a-zA-Z0-9]", "", t) for t in terms[:3] if len(t) >= 3]
        kw = "|".join(dict.fromkeys(stems))[:70]
        if not kw:
            return out
        q = f'[out:json][timeout:20];(nwr["name"~"{kw}",i]({s},{w},{n},{e});nwr["shop"~"{kw}",i]({s},{w},{n},{e});nwr["craft"~"{kw}",i]({s},{w},{n},{e});nwr["office"~"{kw}",i]({s},{w},{n},{e});nwr["amenity"~"{kw}",i]({s},{w},{n},{e});nwr["healthcare"~"{kw}",i]({s},{w},{n},{e}););out center {limit};'
        r = requests.post(MAP_URL, data={"data": q}, headers=HEADERS, timeout=22).json()
        for el in r.get("elements", list()):
            t = el.get("tags", dict())
            nm = t.get("name", "").strip()
            st = (t.get("website") or t.get("contact:website") or "").strip()
            ph = verify_phone(t.get("phone") or t.get("contact:phone") or "")
            if nm and st:
                st = st if st.startswith("http") else "https://" + st
                if is_valid_site(st):
                    out.append({"Business Name": nm, "Website": f"{urlparse(st).scheme}://{urlparse(st).netloc}", "Phone": ph, "Location": city})
    except Exception:
        pass
    return out

def fetch_npi(ind, city, st_code, limit=40):
    out = list()
    if any(city.startswith(prefix) for prefix in ("North ", "South ", "East ", "West ", "Downtown ")):
        return out
    if not any(k in ind.lower() for k in HEALTH_KW):
        return out
    p = {"version": "2.1", "enumeration_type": "NPI-2", "taxonomy_description": ind, "city": city.split(",")[0].strip(), "limit": limit}
    if st_code:
        p["state"] = st_code
    try:
        r = requests.get(NPI_URL, params=p, headers=HEADERS, timeout=8).json()
        for it in r.get("results", list()):
            org = it.get("basic", dict()).get("organization_name", "").strip()
            ad = it.get("addresses", list())
            ph = verify_phone(ad[0].get("telephone_number", "")) if ad else ""
            if org:
                out.append({"Business Name": org.title(), "Website": "", "Phone": ph, "Location": city})
    except Exception:
        pass
    return out

def fetch_web(terms, city):
    out = list()
    qs = list()
    for t in terms[:5]:
        qs.append(f'"{t}" "{city}" contact')
        qs.append(f'{t} in {city} official website')
        qs.append(f'{t} {city} linkedin facebook')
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

def resolve_site(biz):
    if biz["Website"]:
        return biz
    slug = re.sub(r"[^a-z0-9]", "", biz["Business Name"].lower())
    for suffix in ("llc", "inc", "corp", "pc", "pllc", "pa", "ltd"):
        if slug.endswith(suffix) and len(slug) > len(suffix) + 3:
            slug = slug[:-len(suffix)]
    if 3 <= len(slug) <= 28:
        guess = f"https://www.{slug}.com"
        try:
            r = requests.head(guess, headers=HEADERS, timeout=2.0, allow_redirects=True)
            if r.status_code < 400 and is_valid_site(r.url):
                biz["Website"] = f"{urlparse(r.url).scheme}://{urlparse(r.url).netloc}"
                return biz
        except Exception:
            pass
    return biz

def discover_businesses(ind, loc):
    st_code, cities = expand_locations(loc)
    terms = expand_keyword(ind)
    tasks = list()
    with ThreadPoolExecutor(max_workers=24) as pool:
        for c in cities:
            tasks.extend([pool.submit(fetch_osm, terms, c, 1000), pool.submit(fetch_npi, ind, c, st_code, 40), pool.submit(fetch_web, terms, c)])
        raw = [x for f in as_completed(tasks) for x in f.result()]

    no_site = [x for x in raw if not x["Website"]][:120]
    with_site = [x for x in raw if x["Website"]]
    if no_site:
        with ThreadPoolExecutor(max_workers=40) as pool:
            no_site = list(pool.map(resolve_site, no_site))

    ded, seen_names = dict(), set()
    for it in with_site + no_site:
        d = root_domain(it["Website"])
        nkey = re.sub(r"[^a-z0-9]", "", it["Business Name"].lower())
        if not d or d in ded or (nkey and nkey in seen_names):
            if d in ded and not ded[d]["Phone"] and it["Phone"]:
                ded[d]["Phone"] = it["Phone"]
            continue
        ded[d] = it
        if nkey:
            seen_names.add(nkey)
    return list(ded.values()), len(cities)
