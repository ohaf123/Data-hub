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

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"\(?\b[2-9][0-9]{2}\)?[-.\s]?[2-9][0-9]{2}[-.\s]?[0-9]{4}\b")

SKIP_DOMAINS = {
    "yelp.com", "yellowpages.com", "bbb.org", "mapquest.com", "facebook.com",
    "linkedin.com", "instagram.com", "twitter.com", "x.com", "youtube.com",
    "tiktok.com", "indeed.com", "glassdoor.com", "chamberofcommerce.com",
    "dnb.com", "zoominfo.com", "crunchbase.com", "wikipedia.org", "reddit.com"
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

def search_osm(industry, location, limit=150):
    results = []
    try:
        geo = requests.get(
            "https://openstreetmap.org",
            params={"q": location, "format": "json", "limit": 1},
            headers=HEADERS,
            timeout=10,
        ).json()
        if not geo:
            return results
        bb = geo[0]["boundingbox"]
        south, north, west, east = bb[0], bb[1], bb[2], bb[3]
        tag = industry.lower().strip().replace(" ", "_")
        query = f"""
        [out:json][timeout:15];
        (
          node["name"]["website"]({south},{west},{north},{east});
          way["name"]["website"]({south},{west},{north},{east});
        );
        out center {limit};
        """
        resp = requests.post(
            "https://overpass-api.de",
            data={"data": query},
            headers=HEADERS,
            timeout=18,
        ).json()
        kw = industry.lower().strip()
        for el in resp.get("elements", []):
            tags = el.get("tags", {})
            name = tags.get("name", "").strip()
            site = tags.get("website") or tags.get("contact:website") or ""
            cat = " ".join(str(v) for v in tags.values()).lower()
            if name and site and (kw in cat or any(w in cat for w in kw.split())):
                if not site.startswith("http"):
                    site = "https://" + site
                results.append({
                    "Business Name": name,
                    "Website": site,
                    "Phone": tags.get("phone") or tags.get("contact:phone") or "",
                    "Location": location,
                })
    except Exception:
        pass
    return results

def search_web(industry, location, max_results=120):
    results = []
    queries = [
        f'"{industry}" "{location}" contact',
        f'{industry} companies in {location}',
        f'best {industry} {location} official website',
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
                            "Location": location,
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
                if "https://linkedin.com" in low and not socials["LinkedIn"]:
                    socials["LinkedIn"] = href.split("?")[0]
                elif "https://facebook.com" in low and "sharer" not in low and not socials["Facebook"]:
                    socials["Facebook"] = href.split("?")[0]
                elif "https://instagram.com" in low and not socials["Instagram"]:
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

# --- UI ---
st.title("🔎 US Business & Social Intelligence Portal")
st.caption("Live public business directory, contact, and social profile discovery")

col1, col2, col3 = st.columns([2, 2, 1])
with col1:
    industry = st.text_input("Industry or Keyword", placeholder="e.g. Roofing, Dental Clinic, Marketing Agency")
with col2:
    location = st.text_input("US City or State", placeholder="e.g. Austin, TX or Florida")
with col3:
    st.write("")
    st.write("")
    run = st.button("Search Businesses", type="primary", use_container_width=True)

if run:
    if not industry or not location:
        st.warning("Please enter both an industry and a US location.")
    else:
        with st.spinner("Searching public directories & web indexes..."):
            osm_data = search_osm(industry, location)
            web_data = search_web(industry, location)

            merged = {}
            for item in osm_data + web_data:
                dom = root_domain(item["Website"])
                if dom and dom not in merged:
                    merged[dom] = item

            candidates = list(merged.values())

        if not candidates:
            st.error("No businesses found. Try a broader city or industry keyword.")
        else:
            progress = st.progress(0, text=f"Scanning {len(candidates)} websites for emails & social profiles...")
            enriched = []
            with ThreadPoolExecutor(max_workers=12) as pool:
                futures = [pool.submit(enrich_business, c) for c in candidates]
                for i, fut in enumerate(as_completed(futures), 1):
                    enriched.append(fut.result())
                    progress.progress(i / len(candidates), text=f"Enriched {i}/{len(candidates)} businesses...")
            progress.empty()

            df = pd.DataFrame(enriched)[
                ["Business Name", "Website", "Email", "Phone", "LinkedIn", "Facebook", "Instagram", "Location"]
            ]
            st.success(f"Found {len(df)} unique businesses in {location}")
            st.dataframe(df, use_container_width=True, hide_index=True)

            csv = df.to_csv(index=False).encode("utf-8")
            st.download_button(
                "⬇️ Download Results (CSV)",
                data=csv,
                file_name=f"{industry}_{location}_leads.csv".replace(" ", "_").lower(),
                mime="text/csv",
            )
