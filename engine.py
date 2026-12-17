import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
from ddgs import DDGS
from states import STATE_HUBS

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

GEO_URL = "".join(["https://", "nominatim.", "openstreetmap.org", "/search"])
MAP_URL = "".join(["https://", "overpass-api.", "de/api/", "interpreter"])
NPI_URL = "".join(["https://", "npiregistry.cms.", "hhs.gov", "/api/"])

EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")
PHONE_RE = re.compile(r"(?:\+?1[-.\s]?)?\(?([2-9][0-9]{2})\)?[-.\s]?([2-9][0-9]{2})[-.\s]?([0-9]{4})\b")

BAD_DOMAINS = {
    "yelp.com", "yellowpages.com", "bbb.org", "mapquest.com", "facebook.com",
    "linkedin.com", "instagram.com", "twitter.com", "x.com", "youtube.com",
    "tiktok.com", "indeed.com", "glassdoor.com", "chamberofcommerce.com",
    "dnb.com", "zoominfo.com", "crunchbase.com", "wikipedia.org", "reddit.com",
    "healthgrades.com", "zocdoc.com", "vitals.com", "webmd.com", "npidb.org",
    "angi.com", "homeadvisor.com", "thumbtack.com", "houzz.com", "porch.com",
    "nextdoor.com", "manta.com", "superpages.com", "whitepages.com", "alignable.com"
}

BAD_EMAIL_TERMS = (
    "sentry", "example", "wixpress", "squarespace", "shopify", "wordpress",
    "domain.com", "email.com", "yourdomain", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"
)

HEALTH_KEYWORDS = {
    "health", "medical", "clinic", "dental", "dentist", "hospital", "nursing",
    "home care", "home health", "therapy", "chiropractic", "pharmacy", "doctor",
    "physician", "pediatric", "urgent care", "rehab", "behavioral", "orthodontic"
}


def root_domain(url):
    try:
        netloc = urlparse(url).netloc.lower().strip()
        return netloc[4:] if netloc.startswith("www.") else netloc
    except Exception:
        return ""


def is_valid_site(url):
    dom = root_domain(url)
    if not dom or "." not in dom or dom.endswith(".gov") or dom.endswith(".edu"):
        return False
    return not any(b == dom or dom.endswith("." + b) for b in BAD_DOMAINS)


def clean_phone(raw):
    m = PHONE_RE.search(str(raw))
    if not m:
        return ""
    if m.group(2) == "555" or len(set(m.group(1) + m.group(2) + m.group(3))) <= 2:
        return ""
    return f"({m.group(1)}) {m.group(2)}-{m.group(3)}"


def expand_locations(location):
    clean = location.strip().lower()
    if clean in STATE_HUBS:
        return STATE_HUBS[clean]
    for _, (code, hubs) in STATE_HUBS.items():
        if clean == code.lower():
            return code, hubs
    parts = [p.strip() for p in location.split(",")]
    state_code = parts[1].upper() if len(parts) == 2 and len(parts[1]) == 2 else ""
    return state_code, [location.strip()]


def fetch_osm(industry, city, limit=250):
    found = []
    try:
        geo = requests.get(GEO_URL, params={"q": city, "format": "json", "limit": 1, "countrycodes": "us"}, headers=HEADERS, timeout=8).json()
        if not geo:
            return found
        s, n, w, e = geo[0]["boundingbox"]
        q = f'[out:json][timeout:15];(node["name"]["website"]({s},{w},{n},{e});way["name"]["website"]({s},{w},{n},{e});node["name"]["contact:website"]({s},{w},{n},{e});way["name"]["contact:website"]({s},{w},{n},{e}););out center {limit};'
        resp = requests.post(MAP_URL, data={"data": q}, headers=HEADERS, timeout=16).json()
        tokens = [t for t in re.split(r"\W+", industry.lower()) if len(t) > 2]
        for el in resp.get("elements", []):
            tags = el.get("tags", {})
            name = tags.get("name", "").strip()
            site = (tags.get("website") or tags.get("contact:website") or "").strip()
            searchable = f"{name} {' '.join(str(v) for v in tags.values())}".lower()
            if name and site and any(t in searchable for t in tokens):
                site = site if site.startswith("http") else "https://" + site
                if is_valid_site(site):
                    found.append({"Business Name": name, "Website": f"{urlparse(site).scheme}://{urlparse(site).netloc}", "Phone": clean_phone(tags.get("phone") or tags.get("contact:phone") or ""), "Location": city})
    except Exception:
        pass
    return found


def fetch_npi(industry, city, state_code, limit=200):
    found = []
    if not any(k in industry.lower() for k in HEALTH_KEYWORDS):
        return found
    params = {"version": "2.1", "enumeration_type": "NPI-2", "taxonomy_description": industry, "city": city.split(",")[0].strip(), "limit": min(limit, 200)}
    if state_code:
        params["state"] = state_code
    try:
        resp = requests.get(NPI_URL, params=params, headers=HEADERS, timeout=10).json()
        for item in resp.get("results", []):
            org = item.get("basic", {}).get("organization_name", "").strip()
            addrs = item.get("addresses", [])
            phone = clean_phone(addrs[0].get("telephone_number", "")) if addrs else ""
            if org:
                found.append({"Business Name": org.title(), "Website": "", "Phone": phone, "Location": city})
    except Exception:
        pass
    return found


def fetch_web_query(query, city, max_res=35):
    found = []
    try:
        with DDGS() as ddgs:
            for r in ddgs.text(query, region="us-en", max_results=max_res):
                href = r.get("href", "")
                if is_valid_site(href):
                    raw_title = re.split(r"[|\-\–\—:]", r.get("title", ""))[0].strip()
                    dom = root_domain(href)
                    found.append({"Business Name": raw_title if 2 < len(raw_title) < 65 else dom, "Website": f"{urlparse(href).scheme}://{urlparse(href).netloc}", "Phone": clean_phone(r.get("body", "")), "Location": city})
    except Exception:
        pass
    return found


def discover_businesses(industry, location):
    state_code, cities = expand_locations(location)
    tasks = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        for city in cities:
            tasks.append(pool.submit(fetch_osm, industry, city, 250))
            tasks.append(pool.submit(fetch_npi, industry, city, state_code, 200))
            for q in [f'"{industry}" "{city}" "contact"', f'{industry} companies in {city}', f'{industry} services {city} official site', f'top {industry} {city}']:
                tasks.append(pool.submit(fetch_web_query, q, city, 35))
        raw = []
        for fut in as_completed(tasks):
            raw.extend(fut.result())

    deduped = {}
    for item in raw:
        dom = root_domain(item["Website"])
        key = dom if dom else f"npi_{re.sub(r'[^a-z0-9]', '', item['Business Name'].lower())}_{item['Location']}"
        if key not in deduped:
            deduped[key] = item
        elif not deduped[key]["Phone"] and item["Phone"]:
            deduped[key]["Phone"] = item["Phone"]
    return list(deduped.values()), len(cities)


def clean_social(href, platform):
    low = href.lower()
    if any(bad in low for bad in ("/sharer", "/share", "/intent/", "/login", "/signup", "/policies", "/help")):
        return ""
    clean = href.split("?")[0].rstrip("/")
    if platform == "linkedin" and ("https://linkedin.com" in low or "https://linkedin.com" in low):
        return clean
    if platform == "facebook" and "https://facebook.com" in low and len(clean) > 25:
        return clean
    if platform == "instagram" and "https://instagram.com" in low and len(clean) > 26:
        return clean
    return ""


def enrich_single(biz):
    url = biz["Website"]
    emails = set()
    phones = {biz["Phone"]} if biz["Phone"] else set()
    socials = {"LinkedIn": "", "Facebook": "", "Instagram": ""}
    if not url:
        biz.update({"Email": "", "LinkedIn": "", "Facebook": "", "Instagram": ""})
        return biz

    verified_name = ""
    for idx, page in enumerate([url, urljoin(url, "/contact"), urljoin(url, "/contact-us"), urljoin(url, "/about")]):
        try:
            r = requests.get(page, headers=HEADERS, timeout=5, allow_redirects=True)
            if r.status_code != 200 or "text/html" not in r.headers.get("Content-Type", ""):
                continue
            html = r.text
            soup = BeautifulSoup(html, "html.parser")
            if idx == 0 and not verified_name:
                og = soup.find("meta", property="og:site_name")
                if og and og.get("content") and 2 < len(og["content"].strip()) < 60:
                    verified_name = og["content"].strip()

            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                low = href.lower()
                if low.startswith("mailto:"):
                    em = low.replace("mailto:", "").split("?")[0].strip()
                    if EMAIL_RE.match(em) and not any(b in em for b in BAD_EMAIL_TERMS):
                        emails.add(em)
                elif low.startswith("tel:"):
                    ph = clean_phone(href)
                    if ph:
                        phones.add(ph)
                elif "linkedin.com" in low and not socials["LinkedIn"]:
                    socials["LinkedIn"] = clean_social(href, "linkedin")
                elif "facebook.com" in low and not socials["Facebook"]:
                    socials["Facebook"] = clean_social(href, "facebook")
                elif "instagram.com" in low and not socials["Instagram"]:
                    socials["Instagram"] = clean_social(href, "instagram")

            for e in EMAIL_RE.findall(html):
                if not any(b in e.lower() for b in BAD_EMAIL_TERMS):
                    emails.add(e.lower())
            for m in PHONE_RE.finditer(html):
                ph = clean_phone(m.group(0))
                if ph:
                    phones.add(ph)
            if emails and any(socials.values()):
                break
        except Exception:
            continue

    if verified_name:
        biz["Business Name"] = verified_name
    biz["Email"] = ", ".join(sorted(emails)[:2])
    biz["Phone"] = ", ".join(sorted(phones)[:2])
    biz["LinkedIn"] = socials["LinkedIn"]
    biz["Facebook"] = socials["Facebook"]
    biz["Instagram"] = socials["Instagram"]
    return biz


def enrich_batch(candidates, progress_callback=None):
    enriched = []
    total = len(candidates)
    with ThreadPoolExecutor(max_workers=24) as pool:
        futures = [pool.submit(enrich_single, c) for c in candidates]
        for i, fut in enumerate(as_completed(futures), 1):
            enriched.append(fut.result())
            if progress_callback:
                progress_callback(i, total)
    return enriched

