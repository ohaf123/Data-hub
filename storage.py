import re
import sqlite3
from datetime import datetime
from urllib.parse import urlparse

DB_PATH = "leads_vault.db"

UPSERT = """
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
        state_code = COALESCE(NULLIF(excluded.state_code, ''), businesses.state_code),
        industry_tag = CASE
            WHEN instr(businesses.industry_tag, excluded.industry_tag) > 0 THEN businesses.industry_tag
            ELSE trim(businesses.industry_tag || ',' || excluded.industry_tag, ',')
        END,
        updated_at = excluded.updated_at
"""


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
    conn.execute("CREATE INDEX IF NOT EXISTS idx_state ON businesses(state_code)")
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
    now = datetime.utcnow().isoformat()
    tag = industry_tag.lower().strip()
    rows = []
    for r in records:
        dom = root_domain(r.get("Website", ""))
        if not dom:
            nk = re.sub(r"[^a-z0-9]", "", str(r.get("Business Name", "")).lower())
            dom = f"npi_{nk}_{str(r.get('Location', ''))[:40]}"
        rows.append((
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
            tag,
            now,
        ))
    conn = get_conn()
    conn.executemany(UPSERT, rows)
    conn.commit()
    conn.close()
    return len(rows)


def query_vault(industry_tag="", state_code="", location_text="", city=""):
    conn = get_conn()
    clauses, params = [], []
    if industry_tag:
        clauses.append("LOWER(industry_tag) LIKE ?")
        params.append(f"%{industry_tag.lower().strip()}%")
    if state_code:
        clauses.append("UPPER(state_code) = ?")
        params.append(state_code.upper())
    if city:
        clauses.append("LOWER(location) LIKE ?")
        params.append(f"%{city.lower().strip()}%")
    elif location_text and not state_code:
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
                WHEN 'Email Found' THEN 2
                WHEN 'Socials Found' THEN 3
                WHEN 'Contact Only' THEN 4
                ELSE 5
            END
        LIMIT 50000
    """, params)
    rows = cur.fetchall()
    conn.close()
    cols = ["Business Name", "Website", "Email", "Phone", "LinkedIn", "Facebook", "Instagram", "Other Socials", "Verified", "Location"]
    return [dict(zip(cols, row)) for row in rows]


def vault_stats():
    conn = get_conn()
    total = conn.execute("SELECT COUNT(*) FROM businesses").fetchone()[0]
    social = conn.execute("SELECT COUNT(*) FROM businesses WHERE linkedin != '' OR facebook != '' OR instagram != '' OR other_socials != ''").fetchone()[0]
    email = conn.execute("SELECT COUNT(*) FROM businesses WHERE email != ''").fetchone()[0]
    conn.close()
    return total, social, email
