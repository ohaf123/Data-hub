import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin, urlparse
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
    "no-reply", "domain.com", "email.com", "yourdomain", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
)
BAD_SOCIAL = ("/sharer", "/share", "/intent/", "/login", "/signup", "/policies", "/help", "/watch?", "/hashtag/", "share.php", "/plugins/", "/dialog/")


def verify_phone(raw):
    m = PHONE_RE.search(str(raw))
    if not m or m.group(2) == "555" or len(set(m.group(1) + m.group(2) + m.group(3))) <= 2:
        return ""
    return f"({m.group(1)}) {m.group(2)}-{m.group(3)}"


def host_of(u):
    h = urlparse(u if "//" in u else "https://" + u).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def classify(url):
    h = host_of(url)
    if h.endswith("linkedin.com"):
        return "li"
    if h.endswith("facebook.com"):
        return "fb"
    if h.endswith("instagram.com"):
        return "ig"
    if h in ("x.com", "twitter.com"):
        return "x"
    if h.endswith("youtube.com"):
        return "yt"
    return ""


def verify_social(href, kind):
    low = href.lower().strip()
    if any(x in low for x in BAD_SOCIAL):
        return ""
    clean = href.split("?")[0].rstrip("/")
    if clean.startswith("//"):
        clean = "https:" + clean
    path = urlparse(clean if "//" in clean else "https://" + clean).path.strip("/")
    if kind == "li":
        return clean if path.startswith(("company/", "in/", "school/")) else ""
    if kind in ("fb", "ig", "x"):
        return clean if len(path) > 1 else ""
    if kind == "yt":
        return clean if path.startswith(("@", "c/", "channel/", "user/")) else ""
    return ""


def add_social(url, sc, others):
    kind = classify(url)
    if not kind:
        return
    v = verify_social(url, kind)
    if not v:
        return
    if kind == "li":
        sc["LinkedIn"] = sc["LinkedIn"] or v
    elif kind == "fb":
        sc["Facebook"] = sc["Facebook"] or v
    elif kind == "ig":
        sc["Instagram"] = sc["Instagram"] or v
    else:
        others.add(v)


def enrich_single(biz):
    u = biz.get("Website", "")
    base_phone = biz.get("Phone", "") or ""
    em = {e for e in str(biz.get("Email", "")).split(", ") if e}
    ph = set()
    sc = {k: (biz.get(k) or "") for k in ("LinkedIn", "Facebook", "Instagram", "Other Socials")}
    others = {x for x in str(sc["Other Socials"]).split(", ") if x}

    if u:
        dom = host_of(u)
        pages = [u, urljoin(u, "/contact"), urljoin(u, "/about"), urljoin(u, "/contact-us")]
        for pg in pages:
            try:
                r = requests.get(pg, headers=HEADERS, timeout=5, allow_redirects=True)
                if r.status_code != 200 or "text/html" not in r.headers.get("Content-Type", ""):
                    continue
                ht = r.text[:600000]
                sp = BeautifulSoup(ht, "html.parser")
                for script in sp.find_all("script", type="application/ld+json"):
                    for m in re.findall(r'https?://[^"\s\\]+', script.string or ""):
                        add_social(m, sc, others)
                for a in sp.find_all("a", href=True):
                    hr = a["href"].strip()
                    lw = hr.lower()
                    if lw.startswith("mailto:"):
                        e = lw.replace("mailto:", "").split("?")[0].strip()
                        if EMAIL_RE.fullmatch(e) and not any(b in e for b in BAD_EMAIL):
                            em.add(e)
                    elif lw.startswith("tel:"):
                        p = verify_phone(hr)
                        if p:
                            ph.add(p)
                    else:
                        add_social(hr, sc, others)
                for e in EMAIL_RE.findall(ht):
                    if not any(b in e.lower() for b in BAD_EMAIL):
                        em.add(e.lower())
                for m in PHONE_RE.finditer(sp.get_text(" ")[:200000]):
                    p = verify_phone(m.group(0))
                    if p:
                        ph.add(p)
                has_social = sc["LinkedIn"] or sc["Facebook"] or sc["Instagram"] or others
                if em and has_social:
                    break
            except Exception:
                continue
        emails = sorted(em, key=lambda e: (0 if e.endswith(dom) else 1, e))
    else:
        emails = sorted(em)

    phones = ([base_phone] if base_phone else []) + sorted(p for p in ph if p != base_phone)
    sc["Other Socials"] = ", ".join(sorted(others)[:2])
    biz["Email"] = ", ".join(emails[:2])
    biz["Phone"] = ", ".join(phones[:3])
    biz.update(sc)
    has_social = bool(sc["LinkedIn"] or sc["Facebook"] or sc["Instagram"] or sc["Other Socials"])
    if biz["Email"] and has_social:
        biz["Verified"] = "Full Verified"
    elif biz["Email"]:
        biz["Verified"] = "Email Found"
    elif has_social:
        biz["Verified"] = "Socials Found"
    else:
        biz["Verified"] = "Contact Only"
    return biz


def safe_enrich(biz):
    try:
        return enrich_single(biz)
    except Exception:
        for k in ("Email", "LinkedIn", "Facebook", "Instagram", "Other Socials"):
            biz.setdefault(k, "")
        biz["Verified"] = "Contact Only"
        return biz


def enrich_batch(cands, cb=None, workers=60):
    out, tot = [], len(cands)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(safe_enrich, c) for c in cands]
        for i, f in enumerate(as_completed(futs), 1):
            out.append(f.result())
            if cb:
                cb(i, tot)
    return out
