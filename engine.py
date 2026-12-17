_CODE = """
import json, random, re, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
from ddgs import DDGS
from states import STATE_HUBS

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36", "Accept-Language": "en-US,en;q=0.9"}
GEO_URL = "https://nominatim." + "openstreetmap.org/search"
MAP_URL = "https://overpass-api." + "de/api/interpreter"
NPI_URL = "https://npiregistry.cms." + "hhs.gov/api/"

EMAIL_RE = re.compile(r"\\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}\\b")
PHONE_RE = re.compile(r"(?:\\+?1[-.\\s]?)?\\(?([2-9][0-9]{2})\\)?[-.\\s]?([2-9][0-9]{2})[-.\\s]?([0-9]{4})\\b")

BAD_DOMAINS = {
    "yelp.com","yellowpages.com","bbb.org","mapquest.com","facebook.com","linkedin.com",
    "instagram.com","twitter.com","x.com","youtube.com","tiktok.com","indeed.com",
    "glassdoor.com","chamberofcommerce.com","dnb.com","zoominfo.com","crunchbase.com",
    "wikipedia.org","reddit.com","healthgrades.com","zocdoc.com","vitals.com","webmd.com",
    "npidb.org","angi.com","homeadvisor.com","thumbtack.com","houzz.com","porch.com",
    "nextdoor.com","manta.com","superpages.com","whitepages.com","alignable.com",
    "birdeye.com","expertise.com","clutch.co","g2.com","capterra.com","trustpilot.com"
}
BAD_EMAIL = ("sentry","example","wixpress","squarespace","shopify","wordpress","domain.com","email.com","yourdomain",".png",".jpg",".jpeg",".gif",".svg",".webp")
HEALTH_KW = {"health","medical","clinic","dental","dentist","hospital","nursing","home care","home health","therapy","chiropractic","pharmacy","doctor","physician","pediatric","urgent care","rehab","behavioral","orthodontic"}

def root_domain(u):
    try:
        n = urlparse(u).netloc.lower().strip()
        return n[4:] if n.startswith("www.") else n
    except Exception:
        return ""

def is_valid_site(u):
    d = root_domain(u)
    return bool(d and "." in d and not d.endswith((".gov",".edu")) and not any(b == d or d.endswith("." + b) for b in BAD_DOMAINS))

def clean_phone(raw):
    m = PHONE_RE.search(str(raw))
    if not m or m.group(2) == "555" or len(set(m.group(1)+m.group(2)+m.group(3))) <= 2:
        return ""
    return f"({m.group(1)}) {m.group(2)}-{m.group(3)}"

def expand_locations(loc):
    c = loc.strip().lower()
    if c in STATE_HUBS:
        return STATE_HUBS[c]
    for _, (code, hubs) in STATE_HUBS.items():
        if c == code.lower():
            return code, hubs
    p = [x.strip() for x in loc.split(",")]
    return (p[1].upper() if len(p) == 2 and len(p[1]) == 2 else ""), [loc.strip()]

def fetch_osm(ind, city, limit=300):
    out = []
    try:
        g = requests.get(GEO_URL, params={"q": city, "format": "json", "limit": 1, "countrycodes": "us"}, headers=HEADERS, timeout=8).json()
        if not g: return out
        s, n, w, e = g[0]["boundingbox"]
        kw = re.sub(r"[^a-zA-Z0-9\\s]", "", ind).strip().replace(" ", "|")
        q = f'[out:json][timeout:18];(nwr["name"~"{kw}",i]({s},{w},{n},{e});nwr["shop"~"{kw}",i]({s},{w},{n},{e});nwr["craft"~"{kw}",i]({s},{w},{n},{e});nwr["office"~"{kw}",i]({s},{w},{n},{e});nwr["amenity"~"{kw}",i]({s},{w},{n},{e});nwr["healthcare"~"{kw}",i]({s},{w},{n},{e}););out center {limit};'
        r = requests.post(MAP_URL, data={"data": q}, headers=HEADERS, timeout=20).json()
        for el in r.get("elements", []):
            t = el.get("tags", {})
            nm = t.get("name", "").strip()
            st = (t.get("website") or t.get("contact:website") or "").strip()
            ph = clean_phone(t.get("phone") or t.get("contact:phone") or "")
            if nm and st:
                st = st if st.startswith("http") else "https://" + st
                if is_valid_site(st):
                    out.append({"Business Name": nm, "Website": f"{urlparse(st).scheme}://{urlparse(st).netloc}", "Phone": ph, "Location": city})
    except Exception:
        pass
    return out

def fetch_npi(ind, city, st_code, limit=60):
    out = []
    if not any(k in ind.lower() for k in HEALTH_KW): return out
    p = {"version": "2.1", "enumeration_type": "NPI-2", "taxonomy_description": ind, "city": city.split(",")[0].strip(), "limit": min(limit, 100)}
    if st_code: p["state"] = st_code
    try:
        r = requests.get(NPI_URL, params=p, headers=HEADERS, timeout=10).json()
        for it in r.get("results", []):
            org = it.get("basic", {}).get("organization_name", "").strip()
            ad = it.get("addresses", [])
            ph = clean_phone(ad[0].get("telephone_number", "")) if ad else ""
            if org: out.append({"Business Name": org.title(), "Website": "", "Phone": ph, "Location": city})
    except Exception:
        pass
    return out

def fetch_web(ind, city):
    out = []
    qs = [
        f'"{ind}" "{city}" "contact"',
        f'{ind} company {city} "about us"',
        f'{ind} services {city} email phone',
        f'top {ind} firms agencies {city}',
        f'{ind} specialists {city} official site',
        f'{ind} business {city} "@"',
        f'local {ind} providers {city}',
        f'{ind} solutions {city} team'
    ]
    bks = ["auto", "html", "lite"]
    for i, q in enumerate(qs):
        try:
            time.sleep(random.uniform(0.15, 0.4))
            with DDGS() as d:
                for r in d.text(q, region="us-en", backend=bks[i % 3], max_results=45):
                    h = r.get("href", "")
                    if is_valid_site(h):
                        tt = re.split(r"[|\\-\\–\\—:]", r.get("title", ""))[0].strip()
                        out.append({"Business Name": tt if 2 < len(tt) < 65 else root_domain(h), "Website": f"{urlparse(h).scheme}://{urlparse(h).netloc}", "Phone": clean_phone(r.get("body", "")), "Location": city})
        except Exception:
            continue
    return out

def resolve_missing_site(biz):
    if biz["Website"]:
        return biz
    try:
        with DDGS() as d:
            for r in d.text(f'"{biz["Business Name"]}" "{biz["Location"]}"', region="us-en", max_results=3):
                h = r.get("href", "")
                if is_valid_site(h):
                    biz["Website"] = f"{urlparse(h).scheme}://{urlparse(h).netloc}"
                    break
    except Exception:
        pass
    return biz

def discover_businesses(ind, loc):
    st_code, cities = expand_locations(loc)
    tasks = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        for c in cities:
            tasks.extend([pool.submit(fetch_osm, ind, c, 300), pool.submit(fetch_npi, ind, c, st_code, 60), pool.submit(fetch_web, ind, c)])
        raw = [x for f in as_completed(tasks) for x in f.result()]

    # Resolve websites for up to 80 website-less NPI rows so they get socials/emails too
    no_site = [x for x in raw if not x["Website"]][:80]
    with_site = [x for x in raw if x["Website"]]
    if no_site:
        with ThreadPoolExecutor(max_workers=12) as pool:
            no_site = list(pool.map(resolve_missing_site, no_site))

    ded = {}
    for it in with_site + no_site:
        d = root_domain(it["Website"])
        if not d:
            continue
        if d not in ded:
            ded[d] = it
        elif not ded[d]["Phone"] and it["Phone"]:
            ded[d]["Phone"] = it["Phone"]
    return list(ded.values()), len(cities)

def clean_soc(h, p):
    l = h.lower()
    if any(b in l for b in ("/sharer","/share","/intent/","/login","/signup","/policies","/help","/watch?","/hashtag/")):
        return ""
    c = h.split("?")[0].rstrip("/")
    if p == "li" and ("https://linkedin.com" in l or "https://linkedin.com" in l): return c
    if p == "fb" and "https://facebook.com" in l and len(c) > 25: return c
    if p == "ig" and "https://instagram.com" in l and len(c) > 26: return c
    if p == "x" and ("https://twitter.com" in l or "https://x.com" in l) and len(c) > 18: return c
    if p == "yt" and ("https://youtube.com@" in l or "https://youtube.com" in l or "https://youtube.com" in l): return c
    return ""

def enrich_single(biz):
    u = biz["Website"]
    em, ph = set(), ({biz["Phone"]} if biz["Phone"] else set())
    sc = {"LinkedIn": "", "Facebook": "", "Instagram": "", "Other Socials": ""}
    other_socs = set()
    vname = ""

    for idx, pg in enumerate([u, urljoin(u, "/contact"), urljoin(u, "/contact-us"), urljoin(u, "/about")]):
        try:
            r = requests.get(pg, headers=HEADERS, timeout=5, allow_redirects=True)
            if r.status_code != 200 or "text/html" not in r.headers.get("Content-Type", ""): continue
            ht = r.text
            sp = BeautifulSoup(ht, "html.parser")
            if idx == 0 and not vname:
                og = sp.find("meta", property="og:site_name")
                if og and og.get("content") and 2 < len(og["content"].strip()) < 60: vname = og["content"].strip()

            # Parse JSON-LD schema sameAs links
            for script in sp.find_all("script", type="application/ld+json"):
                for m in re.findall(r'https?://[^"\\s]+', script.string or ""):
                    if "linkedin.com" in m.lower() and not sc["LinkedIn"]: sc["LinkedIn"] = clean_soc(m, "li")
                    elif "facebook.com" in m.lower() and not sc["Facebook"]: sc["Facebook"] = clean_soc(m, "fb")
                    elif "instagram.com" in m.lower() and not sc["Instagram"]: sc["Instagram"] = clean_soc(m, "ig")
                    elif ("https://x.com" in m.lower() or "https://twitter.com" in m.lower()):
                        xs = clean_soc(m, "x")
                        if xs: other_socs.add(xs)
                    elif "https://youtube.com" in m.lower():
                        ys = clean_soc(m, "yt")
                        if ys: other_socs.add(ys)

            for a in sp.find_all("a", href=True):
                hr = a["href"].strip()
                lw = hr.lower()
                if lw.startswith("mailto:"):
                    e = lw.replace("mailto:", "").split("?")[0].strip()
