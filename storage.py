import re
import sqlite3
from datetime import datetime
from urllib.parse import urlparse

DB_PATH = "leads_vault.db"

def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS businesses (
            domain TEXT PRIMARY KEY,
            business_name TEXT,
            website TEXT,
            email TEXT,
            phone TEXT,
            linkedin TEXT,
            facebook TEXT,
            instagram TEXT,
            other_socials TEXT,
            verified TEXT,
            location TEXT,
            state_code TEXT,
            industry_tag TEXT,
            updated_at TEXT
        )
    """)
    conn.commit()
    return conn

def root_domain(url):
    try:
        netloc = urlparse(str(url)).netloc.lower().strip()
        return netloc[4:] if netloc.startswith("www.") else netloc
    except Exception:
        return ""

def save_businesses(records, state_code="", industry_tag=""):
    if not records:
        return 0
    conn = get_conn()
    now = datetime.utcnow().isoformat()
    saved = 0
    for r in records:
        dom = root_domain(r.get("Website", ""))
        if not dom:
            nk = re.sub(r"[^a-z0-9]", "", str(r.get("Business Name", "")).lower())
            dom = f"npi_{nk}_{r.get('Location', '')[:15]}"
        if not dom:
            continue
        conn.execute("""
            INSERT INTO businesses (
                domain, business_name, website, email, phone,
                linkedin, facebook, instagram, other_socials,
                verified, location, state_code, industry_tag, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(domain) DO UPDATE SET
                business_name = COALESCE(NULLIF(excluded.business_name, ''), businesses.business_name),
                website = COALESCE(NULLIF(excluded.website, ''), businesses.website),
                email = COALESCE(NULLIF(excluded.email, ''), businesses.email),
                phone = COALESCE(NULLIF(excluded.phone, ''), businesses.phone),
                linkedin = COALESCE(NULLIF(excluded.linkedin, ''), businesses.linkedin),
                facebook = COALESCE(NULLIF(excluded.facebook, ''), businesses.facebook),
                instagram = COALESCE(NULLIF(excluded.instagram, ''), businesses.instagram),
                other_socials = COALESCE(NULLIF(excluded.other_socials, ''), businesses.other_socials),
                verified = COALESCE(NULLIF(excluded.verified, ''), businesses.verified),
                industry_tag = CASE
                    WHEN instr(businesses.industry_tag, excluded.industry_tag) > 0 THEN businesses.industry_tag
                    ELSE trim(businesses.industry_tag || ',' || excluded.industry_tag, ',')
                END,
                updated_at = excluded.updated_at
        """, (
            dom,
            r.get("Business Name", ""),
            r.get("Website", ""),
            r.get("Email", ""),
            r.get("Phone", ""),
            r.get("LinkedIn", ""),
            r.get("Facebook", ""),
            r.get("Instagram", ""),
            r.get("Other Socials", ""),
            r.get("Verified", ""),
            r.get("Location", ""),
            state_code,
            industry_tag.lower().strip(),
            now,
        ))
        saved += 1
    conn.commit()
    conn.close()
    return saved

def query_vault(industry_tag="", state_code="", location_text=""):
    conn = get_conn()
    clauses = list()
    params = list()
    if industry_tag:
        clauses.append("LOWER(industry_tag) LIKE ?")
        params.append(f"%{industry_tag.lower().strip()}%")
    if state_code:
        clauses.append("(UPPER(state_code) = ? OR UPPER(location) LIKE ?)")
        params.extend([state_code.upper(), f"%{state_code.upper()}%"])
    elif location_text:
        clauses.append("LOWER(location) LIKE ?")
        params.append(f"%{location_text.lower().strip()}%")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    cur = conn.execute(f"""
        SELECT business_name, website, email, phone, linkedin, facebook, instagram, other_socials, verified, location
        FROM businesses
        {where_sql}
        ORDER BY
            CASE verified
                WHEN 'Full Verified' THEN 1
                WHEN 'Socials Found' THEN 2
                WHEN 'Contact Only' THEN 3
                ELSE 4
            END
    """, params)
    rows = cur.fetchall()
    conn.close()
    cols = ["Business Name", "Website", "Email", "Phone", "LinkedIn", "Facebook", "Instagram", "Other Socials", "Verified", "Location"]
    return [dict(zip(cols, row)) for row in rows]

def vault_stats():
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]
    with_social = conn.execute("SELECT COUNT(*) FROM businesses WHERE linkedin != '' OR facebook != '' OR instagram != ''").fetchone()[0]
    with_email = conn.execute("SELECT COUNT(*) FROM businesses WHERE email != ''").fetchone()[0]
    conn.close()
    return total, with_social, with_email
