import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup
from ddgs import DDGS

st.set_page_config(page_title="US Business & Social Search", layout="wide")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36"
}

NOMINATIM_API = "https://openstreetmap.org"
OVERPASS_API = "https://overpass-api.de"
NPI_API = "https://hhs.gov"

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"\(?\b[2-9][0-9]{2}\)?[-.\s]?[2-9][0-9]{2}[-.\s]?[0-9]{4}\b")

SKIP_DOMAINS = {
    "yelp.com", "yellowpages.com", "bbb.org", "mapquest.com", "facebook.com",
    "linkedin.com", "instagram.com", "twitter.com", "x.com", "youtube.com",
    "tiktok.com", "indeed.com", "glassdoor.com", "chamberofcommerce.com",
    "dnb.com", "zoominfo.com", "crunchbase.com", "wikipedia.org", "reddit.com",
    "healthgrades.com", "zocdoc.com", "vitals.com", "webmd.com", "npidb.org"
}

STATE_HUBS = {
    "alabama": ("AL", ["Birmingham, AL", "Montgomery, AL", "Huntsville, AL", "Mobile, AL"]),
    "alaska": ("AK", ["Anchorage, AK", "Fairbanks, AK", "Juneau, AK"]),
    "arizona": ("AZ", ["Phoenix, AZ", "Tucson, AZ", "Mesa, AZ", "Scottsdale, AZ"]),
    "arkansas": ("AR", ["Little Rock, AR", "Fayetteville, AR", "Fort Smith, AR"]),
    "california": ("CA", ["Los Angeles, CA", "San Francisco, CA", "San Diego, CA", "San Jose, CA", "Sacramento, CA", "Irvine, CA"]),
    "colorado": ("CO", ["Denver, CO", "Colorado Springs, CO", "Aurora, CO", "Boulder, CO"]),
    "connecticut": ("CT", ["Bridgeport, CT", "New Haven, CT", "Stamford, CT", "Hartford, CT"]),
    "delaware": ("DE", ["Wilmington, DE", "Dover, DE", "Newark, DE"]),
    "florida": ("FL", ["Miami, FL", "Orlando, FL", "Tampa, FL", "Jacksonville, FL", "Fort Lauderdale, FL"]),
    "georgia": ("GA", ["Atlanta, GA", "Savannah, GA", "Augusta, GA", "Alpharetta, GA"]),
    "hawaii": ("HI", ["Honolulu, HI", "Hilo, HI", "Kailua, HI"]),
    "idaho": ("ID", ["Boise, ID", "Meridian, ID", "Nampa, ID"]),
    "illinois": ("IL", ["Chicago, IL", "Aurora, IL", "Naperville, IL", "Rockford, IL"]),
    "indiana": ("IN", ["Indianapolis, IN", "Fort Wayne, IN", "Evansville, IN", "Carmel, IN"]),
    "iowa": ("IA", ["Des Moines, IA", "Cedar Rapids, IA", "Davenport, IA"]),
    "kansas": ("KS", ["Wichita, KS", "Overland Park, KS", "Kansas City, KS"]),
    "kentucky": ("KY", ["Louisville, KY", "Lexington, KY", "Bowling Green, KY"]),
    "louisiana": ("LA", ["New Orleans, LA", "Baton Rouge, LA", "Shreveport, LA"]),
    "maine": ("ME", ["Portland, ME", "Lewiston, ME", "Bangor, ME"]),
    "maryland": ("MD", ["Baltimore, MD", "Rockville, MD", "Frederick, MD", "Bethesda, MD"]),
    "massachusetts": ("MA", ["Boston, MA", "Worcester, MA", "Cambridge, MA", "Springfield, MA"]),
    "michigan": ("MI", ["Detroit, MI", "Grand Rapids, MI", "Ann Arbor, MI", "Lansing, MI"]),
    "minnesota": ("MN", ["Minneapolis, MN", "St. Paul, MN", "Rochester, MN", "Bloomington, MN"]),
    "mississippi": ("MS", ["Jackson, MS", "Gulfport, MS", "Southaven, MS"]),
    "missouri": ("MO", ["Kansas City, MO", "St. Louis, MO", "Springfield, MO", "Columbia, MO"]),
    "montana": ("MT", ["Billings, MT", "Missoula, MT", "Bozeman, MT"]),
    "nebraska": ("NE", ["Omaha, NE", "Lincoln, NE", "Bellevue, NE"]),
    "nevada": ("NV", ["Las Vegas, NV", "Henderson, NV", "Reno, NV"]),
    "new hampshire": ("NH", ["Manchester, NH", "Nashua, NH", "Concord, NH"]),
    "new jersey": ("NJ", ["Newark, NJ", "Jersey City, NJ", "Edison, NJ", "Trenton, NJ"]),
    "new mexico": ("NM", ["Albuquerque, NM", "Las Cruces, NM", "Santa Fe, NM"]),
    "new york": ("NY", ["New York, NY", "Brooklyn, NY", "Buffalo, NY", "Rochester, NY", "Albany, NY"]),
    "north carolina": ("NC", ["Charlotte, NC", "Raleigh, NC", "Greensboro, NC", "Durham, NC"]),
    "north dakota": ("ND", ["Fargo, ND", "Bismarck, ND", "Grand Forks, ND"]),
    "ohio": ("OH", ["Columbus, OH", "Cleveland, OH", "Cincinnati, OH", "Toledo, OH"]),
    "oklahoma": ("OK", ["Oklahoma City, OK", "Tulsa, OK", "Norman, OK"]),
    "oregon": ("OR", ["Portland, OR", "Salem, OR", "Eugene, OR", "Beaverton, OR"]),
    "pennsylvania": ("PA", ["Philadelphia, PA", "Pittsburgh, PA", "Allentown, PA", "Harrisburg, PA"]),
    "rhode island": ("RI", ["Providence, RI", "Warwick, RI", "Cranston, RI"]),
    "south carolina": ("SC", ["Charleston, SC", "Columbia, SC", "Greenville, SC"]),
    "south dakota": ("SD", ["Sioux Falls, SD", "Rapid City, SD", "Aberdeen, SD"]),
    "tennessee": ("TN", ["Nashville, TN", "Memphis, TN", "Knoxville, TN", "Chattanooga, TN"]),
    "texas": ("TX", ["Houston, TX", "Dallas, TX", "Austin, TX", "San Antonio, TX", "Fort Worth, TX", "El Paso, TX"]),
    "utah": ("UT", ["Salt Lake City, UT", "West Valley City, UT", "Provo, UT", "Sandy, UT"]),
    "vermont": ("VT", ["Burlington, VT", "South Burlington, VT", "Rutland, VT"]),
    "virginia": ("VA", ["Virginia Beach, VA", "Richmond, VA", "Arlington, VA", "Norfolk, VA"]),
    "washington": ("WA", ["Seattle, WA", "Spokane, WA", "Tacoma, WA", "Bellevue, WA"]),
    "west virginia": ("WV", ["Charleston, WV", "Huntington, WV", "Morgantown, WV"]),
    "wisconsin": ("WI", ["Milwaukee, WI", "Madison, WI", "Green Bay, WI"]),
    "wyoming": ("WY", ["Cheyenne, WY", "Casper, WY", "Laramie, WY"]),
}

HEALTH_KEYWORDS = {
    "health", "medical", "clinic", "dental", "dentist", "hospital", "nursing",
    "home care", "home health", "therapy", "chiropractic", "pharmacy", "doctor",
    "physician", "pediatric", "urgent care", "rehab", "behavioral", "orthodontic"
}


def root_domain(url):
    try:
        netloc = urlparse(url).netloc.lower()
        return netloc[4:] if netloc.startswith("www.") else netloc
    except Exception:
        return ""


def is_valid_business_site(url):
    dom = root_domain(url)
    if not dom or "." not in dom:
        return False
    return not any(skip in dom for skip in SKIP_DOMAINS)


def expand_locations(location):
    clean = location.strip().lower()
    if clean in STATE_HUBS:
        return STATE_HUBS[clean]
    for state_name, (code, hubs) in STATE_HUBS.items():
        if clean == code.lower():
            return code, hubs
    state_code = ""
    parts = [p.strip() for p in location.split(",")]
    if len(parts) == 2 and len(parts[1]) == 2:
        state_code = parts[1].upper()
    return state_code, [location.strip()]


def search_osm(industry, city, limit=150):
    results = []
    try:
        geo = requests.get(
            NOMINATIM_API,
            params={"q": city, "format": "json", "limit": 1},
            headers=HEADERS,
            timeout=10,
        ).json()
        if not geo:
            return results
        bb = geo[0]["boundingbox"]
        south, north, west, east = bb[0], bb[1], bb[2], bb[3]
        query = f"""
        [out:json][timeout:18];
        (
          node["name"]["website"]({south},{west},{north},{east});
          way["name"]["website"]({south},{west},{north},{east});
        );
        out center {limit};
        """
        resp = requests.post(
            OVERPASS_API,
            data={"data": query},
            headers=HEADERS,
            timeout=20,
        ).json()
        words = [w for w in industry.lower().split() if len(w) > 2]
        for el in resp.get("elements", []):
            tags = el.get("tags", {})
            name = tags.get("name", "").strip()
            site = tags.get("website") or tags.get("contact:website") or ""
            blob = f"{name} {' '.join(str(v) for v in tags.values())}".lower()
            if name and site and any(w in blob for w in words):
                if not site.startswith("http"):
                    site = "https://" + site
                results.append({
                    "Business Name": name,
                    "Website": site,
                    "Phone": tags.get("phone") or tags.get("contact:phone") or "",
                    "Location": city,
                })
    except Exception:
        pass
    return results


def search_npi(industry, city, state_code, limit=150):
    results = []
    if not any(k in industry.lower() for k in HEALTH_KEYWORDS):
        return results
    city_only = city.split(",")[0].strip()
    params = {
        "version": "2.1",
        "enumeration_type": "NPI-2",
        "taxonomy_description": industry,
        "city": city_only,
        "limit": min(limit, 200),
    }
    if state_code:
        params["state"] = state_code
    try:
        resp = requests.get(
            NPI_API,
            params=params,
            headers=HEADERS,
            timeout=12,
        ).json()
        for item in resp.get("results", []):
            basic = item.get("basic", {})
            org_name = basic.get("organization_name", "").strip()
            addrs = item.get("addresses", [])
            phone = addrs[0].get("telephone_number", "") if addrs else ""
            if org_name:
                results.append({
                    "Business Name": org_name.title(),
                    "Website": "",
                    "Phone": phone,
                    "Location": city,
                })
    except Exception:
        pass
    return results


def search_web(industry, city, max_results=120):
    results = []
    queries = [
        f'"{industry}" "{city}" contact',
        f'{industry} companies in {city}',
        f'best {industry} {city} official website',
        f'{industry} services {city} phone email',
    ]
    seen = set()
    try:
        with DDGS() as ddgs:
            for q in queries:
                for r in ddgs.text(q, region="us-en", max_results=max_results // len(queries)):
                    href = r.get("href", "")
                    title = r.get("title", "").split("|")[0].split("-")[0].strip()
                    dom = root_domain(href)
                    if is_valid_business_site(href) and dom not in seen:
                        seen.add(dom)
                        results.append({
                            "Business Name": title or dom,
                            "Website": f"{urlparse(href).scheme}://{urlparse(href).netloc}",
                            "Phone": "",
                            "Location": city,
                        })
    except Exception:
        pass
    return results


def enrich_business(biz):
    url = biz["Website"]
    emails, phones = set(), set()
    socials = {"LinkedIn": "", "Facebook": "", "Instagram": ""}
    if biz["Phone"]:
        phones.add(biz["Phone"])

    if not url:
        biz.update({"Email": "", "LinkedIn": "", "Facebook": "", "Instagram": ""})
        return biz

    pages = [url, urljoin(url, "/contact"), urljoin(url, "/contact-us"), urljoin(url, "/about")]
    for page in pages:
        try:
            r = requests.get(page, headers=HEADERS, timeout=6, allow_redirects=True)
            if r.status_code != 200 or "text/html" not in r.headers.get("Content-Type", ""):
                continue
            html = r.text
            for e in EMAIL_RE.findall(html):
                if not any(x in e.lower() for x in ["sentry", "example", ".png", ".jpg", "wixpress"]):
                    emails.add(e.lower())
            for p in PHONE_RE.findall(html):
                phones.add(p)

            soup = BeautifulSoup(html, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                low = href.lower()
                if "linkedin.com" in low and not socials["LinkedIn"]:
                    socials["LinkedIn"] = href.split("?")[0]
                elif "facebook.com" in low and "sharer" not in low and not socials["Facebook"]:
                    socials["Facebook"] = href.split("?")[0]
                elif "instagram.com" in low and not socials["Instagram"]:
                    socials["Instagram"] = href.split("?")[0]
            if emails and any(socials.values()):
                break
        except Exception:
            continue

    biz["Email"] = ", ".join(sorted(emails)[:2])
    biz["Phone"] = ", ".join(sorted(phones)[:2])
    biz["LinkedIn"] = socials["LinkedIn"]
    biz["Facebook"] = socials["Facebook"]
    biz["Instagram"] = socials["Instagram"]
    return biz


st.title("🔎 US Business & Social Intelligence Portal")
st.caption("Multi-source U.S. business discovery across OpenStreetMap, U.S. NPI Registry, and live web indexes")

col1, col2, col3 = st.columns([2, 2, 1])
with col1:
    industry = st.text_input("Industry or Keyword", placeholder="e.g. Home Health, Roofing, Marketing Agency")
with col2:
    location = st.text_input("US City or Full State", placeholder="e.g. Austin, TX or Texas or TX")
with col3:
    st.write("")
    st.write("")
    run = st.button("Search Businesses", type="primary", use_container_width=True)

if run:
    if not industry or not location:
        st.warning("Please enter both an industry and a US city or state.")
    else:
        state_code, target_cities = expand_locations(location)
        with st.spinner(f"Querying 3 live data engines across {len(target_cities)} U.S. hub(s)..."):
            raw_records = []
            for city in target_cities:
                raw_records.extend(search_osm(industry, city))
                raw_records.extend(search_web(industry, city))
                raw_records.extend(search_npi(industry, city, state_code))

            merged = {}
            for item in raw_records:
                dom = root_domain(item["Website"])
                key = dom if dom else f"npi_{item['Business Name'].lower()}_{item['Location'].lower()}"
                if key not in merged:
                    merged[key] = item

            candidates = list(merged.values())

        if not candidates:
            st.error("No businesses found. Try a broader city or industry keyword.")
        else:
            progress = st.progress(0, text=f"Scanning {len(candidates)} businesses for emails & social profiles...")
            enriched = []
            with ThreadPoolExecutor(max_workers=15) as pool:
                futures = [pool.submit(enrich_business, c) for c in candidates]
                for i, fut in enumerate(as_completed(futures), 1):
                    enriched.append(fut.result())
                    progress.progress(i / len(candidates), text=f"Enriched {i}/{len(candidates)} businesses...")
            progress.empty()

            df = pd.DataFrame(enriched)[
                ["Business Name", "Website", "Email", "Phone", "LinkedIn", "Facebook", "Instagram", "Location"]
            ]
            st.success(f"Found {len(df)} unique U.S. businesses for '{industry}' in {location}")
            st.dataframe(df, use_container_width=True, hide_index=True)

            csv = df.to_csv(index=False).encode("utf-8")
            st.download_button(
                "⬇️ Download Results (CSV)",
                data=csv,
                file_name=f"{industry}_{location}_leads.csv".replace(" ", "_").lower(),
                mime="text/csv",
            )

