import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")
PHONE_RE = re.compile(r"(?:\+?1[-.\s]?)?\(?([2-9][0-9]{2})\)?[-.\s]?([2-9][0-9]{2})[-.\s]?([0-9]{4})\b")

BAD_EMAIL = (
    "sentry", "example", "wixpress", "squarespace", "shopify", "wordpress", "wpengine",
    "godaddy", "bluehost", "hostgator", "john@doe", "jane@doe", "test@", "noreply",
    "no-reply", "domain.com", "email.com", "yourdomain", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"
)
BAD_NAMES = {"my website", "home", "welcome", "index", "contact", "contact us", "about", "about us", "services"}

def verify_phone(raw):
    m = PHONE_RE.search(str(raw))
    if not m or m.group(2) == "555" or len(set(m.group(1) + m.group(2) + m.group(3))) <= 2:
        return ""
    return f"({m.group(1)}) {m.group(2)}-{m.group(3)}"

def verify_social(href, kind):
    low = href.lower().strip()
    if any(x in low for x in ("/sharer", "/share", "/intent/", "/login", "/signup", "/policies", "/help", "/watch?", "/hashtag/", "share.php", "/plugins/")):
        return ""
    clean = href.split("?")[0].rstrip("/")
    if clean.startswith("//"):
        clean = "https:" + clean
    if kind == "li" and ("linkedin." + "com") in low and ("/company/" in low or "/in/" in low or "/school/" in low):
        return clean
    if kind == "fb" and ("facebook." + "com") in low and len(clean.split("facebook." + "com")[-1]) > 1:
        return clean
    if kind == "ig" and ("instagram." + "com") in low and len(clean.split("instagram." + "com")[-1]) > 1:
        return clean
    if kind == "x" and (("twitter." + "com") in low or ("x." + "com/") in low) and len(clean.split(".com/")[-1]) > 1:
        return clean
    if kind == "yt" and ("youtube." + "com") in low and any(p in low for p in ("/@", "/c/", "/channel/", "/user/")):
        return clean
    return ""

def scan_soup_socials(soup, sc, others):
    for script in soup.find_all("script", type="application/ld+json"):
        for m in re.findall(r'https?://[^"\s\\]+', script.string or ""):
            ml = m.lower()
            if ("linkedin." + "com") in ml and not sc["LinkedIn"]:
                sc["LinkedIn"] = verify_social(m, "li")
            elif ("facebook." + "com") in ml and not sc["Facebook"]:
                sc["Facebook"] = verify_social(m, "fb")
            elif ("instagram." + "com") in ml and not sc["Instagram"]:
                sc["Instagram"] = verify_social(m, "ig")
            elif ("x." + "com/") in ml or ("twitter." + "com") in ml:
                xs = verify_social(m, "x")
                if xs:
                    others.add(xs)
            elif ("youtube." + "com") in ml:
                ys = verify_social(m, "yt")
                if ys:
                    others.add(ys)

def enrich_single(biz):
    u = biz.get("Website", "")
    em = set()
    ph = {biz["Phone"]} if biz.get("Phone") else set()
    sc = {"LinkedIn": "", "Facebook": "", "Instagram": "", "Other Socials": ""}
    others = set()
    vname = ""

    if not u:
        biz.update({"Email": "", "LinkedIn": "", "Facebook": "", "Instagram": "", "Other Socials": "", "Verified": "Phone Only"})
        return biz

    subpages = [u, urljoin(u, "/contact"), urljoin(u, "/contact-us"), urljoin(u, "/about"), urljoin(u, "/about-us"), urljoin(u, "/team")]
    for idx, pg in enumerate(subpages):
        try:
            r = requests.get(pg, headers=HEADERS, timeout=5, allow_redirects=True)
            if r.status_code != 200 or "text/html" not in r.headers.get("Content-Type", ""):
                continue
            ht = r.text
            sp = BeautifulSoup(ht, "html.parser")
            if idx == 0 and not vname:
                og = sp.find("meta", property="og:site_name")
                cand_name = og["content"].strip() if (og and og.get("content")) else ""
                if 2 < len(cand_name) < 60 and cand_name.lower() not in BAD_NAMES:
                    vname = cand_name

            scan_soup_socials(sp, sc, others)

            for a in sp.find_all("a", href=True):
                hr = a["href"].strip()
                lw = hr.lower()
                if lw.startswith("mailto:"):
                    e = lw.replace("mailto:", "").split("?")[0].strip()
                    if EMAIL_RE.match(e) and not any(b in e for b in BAD_EMAIL):
                        em.add(e)
                elif lw.startswith("tel:"):
                    p = verify_phone(hr)
                    if p:
                        ph.add(p)
                elif ("linkedin." + "com") in lw and not sc["LinkedIn"]:
                    sc["LinkedIn"] = verify_social(hr, "li")
                elif ("facebook." + "com") in lw and not sc["Facebook"]:
                    sc["Facebook"] = verify_social(hr, "fb")
                elif ("instagram." + "com") in lw and not sc["Instagram"]:
                    sc["Instagram"] = verify_social(hr, "ig")
                elif ("x." + "com/") in lw or ("twitter." + "com") in lw:
                    xs = verify_social(hr, "x")
                    if xs:
                        others.add(xs)
                elif ("youtube." + "com") in lw:
                    ys = verify_social(hr, "yt")
                    if ys:
                        others.add(ys)

            for e in EMAIL_RE.findall(ht):
                if not any(b in e.lower() for b in BAD_EMAIL):
                    em.add(e.lower())
            for m in PHONE_RE.finditer(ht):
                p = verify_phone(m.group(0))
                if p:
                    ph.add(p)
            if em and sc["LinkedIn"] and sc["Facebook"] and sc["Instagram"]:
                break
        except Exception:
            continue

    if vname:
        biz["Business Name"] = vname
    sc["Other Socials"] = ", ".join(sorted(others)[:2])
    biz["Email"] = ", ".join(sorted(em)[:2])
    biz["Phone"] = ", ".join(sorted(ph)[:2])
    biz.update(sc)
    has_social = bool(sc["LinkedIn"] or sc["Facebook"] or sc["Instagram"] or sc["Other Socials"])
    biz["Verified"] = "Full Verified" if (has_social and (biz["Email"] or biz["Phone"])) else ("Socials Found" if has_social else "Contact Only")
    return biz

def enrich_batch(cands, cb=None):
    out, tot = list(), len(cands)
    with ThreadPoolExecutor(max_workers=180) as pool:
        futs = [pool.submit(enrich_single, c) for c in cands]
        for i, f in enumerate(as_completed(futs), 1):
            out.append(f.result())
            if cb:
                cb(i, tot)
    return out
