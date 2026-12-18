
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse
import duckdb
import requests
from ddgs import DDGS
from states import STATE_HUBS
from enricher import verify_phone, enrich_batch

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36"}
MAP_URL = "https://overpass-api." + "de/api/interpreter"
NPI_URL = "https://npiregistry.cms." + "hhs.gov/api/"
OVERTURE_S3 = "s3://overturemaps-us-west-2/release/2025-05-21.0/theme=places/type=place/*"

BAD_DOMAINS = {
    "yelp.com", "yellowpages.com", "bbb.org", "mapquest.com", "facebook.com", "linkedin.com",
    "instagram.com", "twitter.com", "x.com", "youtube.com", "tiktok.com", "indeed.com",
    "glassdoor.com", "chamberofcommerce.com", "dnb.com", "zoominfo.com", "crunchbase.com",
    "wikipedia.org", "reddit.com", "healthgrades.com", "zocdoc.com", "vitals.com", "webmd.com",
    "npidb.org", "angi.com", "homeadvisor.com", "thumbtack.com", "houzz.com", "porch.com",
    "nextdoor.com", "manta.com", "superpages.com", "whitepages.com", "alignable.com",
    "birdeye.com", "expertise.com", "clutch.co", "g2.com", "capterra.com", "trustpilot.com"
}

UNIVERSAL_NICHES = {
    "it": ["IT services", "managed IT", "software development", "cybersecurity", "cloud consulting", "IT support"],
    "tech": ["technology", "SaaS", "software", "IT consulting", "digital agency"],
    "restaurant": ["restaurant", "cafe", "bistro", "diner", "pizzeria", "catering", "steakhouse"],
    "healthcare": ["healthcare", "medical clinic", "hospital", "urgent care", "medical practice", "outpatient facility"],
    "home care": ["home care", "home health", "senior care", "in-home care", "caregiver agency", "assisted living"],
    "home health": ["home health", "home care", "skilled nursing", "hospice", "rehabilitation agency"],
    "dental": ["dental", "dentist", "orthodontist", "cosmetic dentistry", "oral surgery", "pediatric dentist"],
    "agency": ["agency", "staffing agency", "marketing agency", "recruiting agency", "creative agency", "insurance agency"],
    "facility": ["facility", "nursing facility", "assisted living", "rehab center", "care facility", "storage facility"],
    "contractor": ["contractor", "general contractor", "remodeling", "construction", "home builder", "roofing"],
    "plumber": ["plumber", "plumbing", "drain cleaning", "water heater", "pipe repair"],
    "cleaning": ["cleaning", "janitorial", "maid service", "commercial cleaning", "carpet cleaning", "house cleaning"],
    "hvac": ["HVAC", "air conditioning", "heating and cooling", "furnace repair", "duct cleaning"],
    "marketing": ["digital marketing", "SEO agency", "advertising agency", "branding", "social media agency"],
    "legal": ["law firm", "attorney", "lawyer", "legal services"],
    "real estate": ["real estate", "realtor", "property management", "realty"],
}

STOP_WORDS = {"company", "companies", "service", "services", "business", "businesses", "shop", "shops", "store", "stores", "in", "near", "best", "top"}
HEALTH_KW = {"health", "healthcare", "medical", "clinic", "dental", "dentist", "hospital", "nursing", "home care", "home health", "therapy", "chiropractic", "pharmacy", "doctor", "physician", "rehab", "orthodontic", "hospice", "assisted", "care", "facility"}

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
    raw_low = ind.strip().lower()
    if raw_low in UNIVERSAL_NICHES:
        return UNIVERSAL_NICHES[raw_low]
    words = [w for w in re.split(r"\W+", raw_low) if w and w not in STOP_WORDS]
    core = " ".join(words) if words else raw_low
    if core in UNIVERSAL_NICHES:
        return UNIVERSAL_NICHES[core]
    stem = core[:-3] if core.endswith("ing") and len(core) > 5 else (core[:-1] if core.endswith("s") and len(core) > 4 else core)
    return list(dict.fromkeys([core, stem, f"{core} company", f"{core} services", f"{core} agency", f"{core} contractor"]))

def expand_locations(loc):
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

def fetch_statewide_osm(terms, is_state, state_code, fallback_loc, limit=12000):
    out = list()
    stems = [re.sub(r"[^a-zA-Z0-9]", "", t) for t in terms[:3] if len(t) >= 3]
    kw = "|".join(dict.fromkeys(stems))[:75]
    if not kw:
        return out
    try:
        if is_state and state_code:
            area_block = f'area["ISO3166-2"="US-{state_code}"]->.searchArea;'
        else:
            city_only = fallback_loc.split(",")[0].strip()
            area_block = f'area["name"="{city_only}"]->.searchArea;'

        q = f"""
        [out:json][timeout:45];
        {area_block}
        (
          nwr["name"~"{kw}",i](area.searchArea);
          nwr["shop"~"{kw}",i](area.searchArea);
          nwr["craft"~"{kw}",i](area.searchArea);
          nwr["office"~"{kw}",i](area.searchArea);
          nwr["amenity"~"{kw}",i](area.searchArea);
          nwr["healthcare"~"{kw}",i](area.searchArea);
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
                loc_label = f"{city_tag}, {state_code}" if state_code and state_code not in str(city_tag) else str(city_tag)
                out.append({"Business Name": nm, "Website": site_clean, "Phone": ph, "Location": loc_label})
    except Exception:
        pass
    return out

def fetch_overture(terms, state_code, city_filter="", limit=3000):
    out = list()
    if not state_code:
        return out
    try:
        con = duckdb.connect()
        con.execute("INSTALL httpfs; LOAD httpfs; SET s3_region='us-west-2';")
        like_clauses = " OR ".join([f"LOWER(names.primary) LIKE '%{t.lower().replace(chr(39), '')}%'" for t in terms[:3]])
        city_sql = f"AND LOWER(addresses[1].locality) = '{city_filter.lower().replace(chr(39), '')}'" if city_filter else ""
        sql = f"""
        SELECT names.primary AS name, websites[1] AS site, phones[1] AS phone, addresses[1].locality AS city
        FROM read_parquet('{OVERTURE_S3}', filename=true, hive_partitioning=1)
        WHERE addresses[1].country = 'US'
          AND addresses[1].region = '{state_code}'
          {city_sql}
          AND ({like_clauses})
        LIMIT {limit}
        """
        rows = con.execute(sql).fetchall()
        for nm, st, ph, ct in rows:
            if not nm:
                continue
            site_clean = ""
            if st:
                s = str(st).strip()
                s = s if s.startswith("http") else "https://" + s
                if is_valid_site(s):
                    site_clean = f"{urlparse(s).scheme}://{urlparse(s).netloc}"
            phone_clean = verify_phone(ph or "")
            if site_clean or phone_clean:
                out.append({"Business Name": str(nm).strip(), "Website": site_clean, "Phone": phone_clean, "Location": f"{ct or ''}, {state_code}".strip(", ")})
    except Exception:
        pass
    return out

def fetch_npi_bulk(ind, state_code, cities):
    out = list()
    if not any(k in ind.lower() for k in HEALTH_KW):
        return out
    clean_cities = [c for c in cities if not any(c.startswith(p) for p in ("North ", "South ", "East ", "West ", "Downtown "))]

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

    with ThreadPoolExecutor(max_workers=12) as pool:
        for batch in pool.map(pull_city, clean_cities[:18]):
            out.extend(batch)
    return out

def fetch_web_hub(terms, city):
    out = list()
    t0 = terms[0]
    t1 = terms[1] if len(terms) > 1 else t0
    qs = [
        f'"{t0}" "{city}" contact',
        f'{t0} {city} official website',
        f'{t1} {city} phone email',
        f'{t0} {city} linkedin facebook',
    ]
    bks = ["auto", "html", "lite"]
    for i, q in enumerate(qs):
        try:
            time.sleep(random.uniform(0.1, 0.25))
            with DDGS() as d:
                for r in d.text(q, region="us-en", backend=bks[i % 3], max_results=50):
                    h = r.get("href", "")
                    if is_valid_site(h):
                        tt = re.split(r"[|\-\–\—:]", r.get("title", ""))[0].strip()
                        out.append({
                            "Business Name": tt if 2 < len(tt) < 65 else root_domain(h),
                            "Website": f"{urlparse(h).scheme}://{urlparse(h).netloc}",
                            "Phone": verify_phone(r.get("body", "")),
                            "Location": city,
                        })
        except Exception:
            continue
    return out

def discover_businesses(ind, loc):
    is_state, st_code, cities = expand_locations(loc)
    terms = expand_keyword(ind)
    city_filter = "" if is_state else loc.split(",")[0].strip()
    raw = list()

    with ThreadPoolExecutor(max_workers=20) as pool:
        futs = [
            pool.submit(fetch_statewide_osm, terms, is_state, st_code, loc, 12000),
            pool.submit(fetch_overture, terms, st_code, city_filter, 3000),
            pool.submit(fetch_npi_bulk, ind, st_code, cities),
        ]
        for c in cities[:18]:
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
