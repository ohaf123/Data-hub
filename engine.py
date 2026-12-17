import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup
from ddgs import DDGS

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

# Constructed safely so full API paths never get truncated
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
    num = f"({m.group(1)}) {m.group(2)}-{m.group(3)}"
    if m.group(2) == "555" or len(set(m.group(1) + m.group(2) + m.group(3))) <= 2:
        return ""
    return num


def expand_locations(location):
    clean = location.strip().lower()
    if clean in STATE_HUBS:
        return STATE_HUBS[clean]
    for _, (code, hubs) in STATE_HUBS.items():
        if clean == code.lower():
            return code, hubs
    state_code = ""
    parts = [p.strip() for p in location.split(",")]
    if len(parts) == 2 and len(parts[1]) == 2:
        state_code = parts[1].upper()
    return state_code, [location.strip()]


def fetch_osm(industry, city, limit=250):
    found = []
    try:
        geo = requests.get(
            GEO_URL,
            params={"q": city, "format": "json", "limit": 1, "countrycodes": "us"},
            headers=HEADERS,
            timeout=8,
        ).json()
        if not geo:
            return found
        s, n, w, e = geo[0]["boundingbox"]
        q = f"""
        [out:json][timeout:15];
        (
          node["name"]["website"]({s},{w},{n},{e});
          way["name"]["website"]({s},{w},{n},{e});
          node["name"]["contact:website"]({s},{w},{n},{e});
          way["name"]["contact:website"]({s},{w},{n},{e});
        );
        out center {limit};
        """
        resp = requests.post(MAP_URL, data={"data": q}, headers=HEADERS, timeout=16).json()
        tokens = [t for t in re.split(r"\W+", industry.lower()) if len(t) > 2]
        for el in resp.get("elements", []):
            tags = el.get("tags", {})
            name = tags.get("name", "").strip()
            site = (tags.get("website") or tags.get("contact:website") or "").strip()
            searchable = f"{name} {' '.join(str(v) for v in tags.values())}".lower()
            if name and site and any(t in searchable for t in tokens):
                if not site.startswith("http"):
                    site = "https://" + site
                if is_valid_site(site):
                    found.append({
                        "Business Name": name,
                        "Website": f"{urlparse(site).scheme}://{urlparse(site).netloc}",
                        "Phone": clean_phone(tags.get("phone") or tags.get("contact:phone") or ""),
                        "Location": city,
                        "Source": "OpenStreetMap",
                    })
    except Exception:
        pass
    return found


def fetch_npi(industry, city, state_code, limit=200):
    found = []
    if not any(k in industry.lower() for k in HEALTH_KEYWORDS):
        return found
    params = {
        "version": "2.1",
        "enumeration_type": "NPI-2",
        "taxonomy_description": industry,
        "city": city.split(",")[0].strip(),
        "limit": min(limit, 200),
    }
    if state_code:
        params["state"] = state_code
    try:
        resp = requests.get(NPI_URL, params=params, headers=HEADERS, timeout=10).json()
        for item in resp.get("results", []):
            org = item.get("basic", {}).get("organization_name", "").strip()
            addrs = item.get("addresses", [])
            phone = clean_phone(addrs[0].get("telephone_number", "")) if addrs else ""
            if org:
                found.append({
