import pandas as pd
import streamlit as st
from storage import get_conn


@st.cache_data(ttl=300)
def vault_filters():
    conn = get_conn()
    states = [r[0] for r in conn.execute("SELECT DISTINCT state_code FROM businesses WHERE state_code != '' ORDER BY 1")]
    verified = [r[0] for r in conn.execute("SELECT DISTINCT verified FROM businesses WHERE verified != '' ORDER BY 1")]
    raw_tags = [r[0] for r in conn.execute("SELECT DISTINCT industry_tag FROM businesses WHERE industry_tag != ''")]
    conn.close()
    tags = sorted({t.strip() for row in raw_tags for t in row.split(",") if t.strip()})
    return states, verified, tags


def render_vault_browser():
    with st.expander("📂 Browse Master Vault (all saved data)"):
        states, verified, tags = vault_filters()

        a, b, c = st.columns(3)
        state = a.selectbox("State", ["All"] + states)
        industry = b.selectbox("Industry", ["All"] + tags)
        status = c.selectbox("Status", ["All"] + verified)

        d, e, f, g = st.columns([3, 1, 1, 1])
        text = d.text_input("Search name, website or city")
        need_email = e.checkbox("Has email")
        need_social = f.checkbox("Has socials")
        limit = g.selectbox("Rows", [1000, 5000, 20000, 50000])

        clauses, params = [], []
        if state != "All":
            clauses.append("state_code = ?")
            params.append(state)
        if industry != "All":
            clauses.append("LOWER(industry_tag) LIKE ?")
            params.append(f"%{industry.lower()}%")
        if status != "All":
            clauses.append("verified = ?")
            params.append(status)
        if text.strip():
            like = f"%{text.strip().lower()}%"
            clauses.append("(LOWER(business_name) LIKE ? OR LOWER(website) LIKE ? OR LOWER(location) LIKE ?)")
            params.extend([like, like, like])
        if need_email:
            clauses.append("email != ''")
        if need_social:
            clauses.append("(linkedin != '' OR facebook != '' OR instagram != '' OR other_socials != '')")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        conn = get_conn()
        total = conn.execute(f"SELECT COUNT(*) FROM businesses {where}", params).fetchone()[0]
        df = pd.read_sql_query(
            f"""
            SELECT business_name AS "Business Name", website AS "Website", email AS "Email",
                   phone AS "Phone", linkedin AS "LinkedIn", facebook AS "Facebook",
                   instagram AS "Instagram", other_socials AS "Other Socials",
                   verified AS "Verified", location AS "Location", state_code AS "State",
                   industry_tag AS "Industry", updated_at AS "Last Updated"
            FROM businesses {where}
            ORDER BY updated_at DESC
            LIMIT {int(limit)}
            """,
            conn,
            params=params,
        )
        by_state = pd.read_sql_query(
            f"SELECT state_code AS State, COUNT(*) AS Businesses FROM businesses {where} GROUP BY state_code ORDER BY 2 DESC",
            conn,
            params=params,
        )
        conn.close()

        st.write(f"**{total:,}** matching businesses in the vault (showing {len(df):,})")
        st.dataframe(df, use_container_width=True, hide_index=True)
        st.download_button(
            f"⬇️ Download these {len(df):,} rows (CSV)",
            df.to_csv(index=False).encode("utf-8"),
            "vault_export.csv",
            "text/csv",
        )
        if st.checkbox("Show counts by state"):
            st.bar_chart(by_state.set_index("State"))
