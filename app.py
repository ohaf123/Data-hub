import os
import traceback
import pandas as pd
import streamlit as st

os.environ.setdefault("DUCKDB_MEM", "500MB")
st.set_page_config(page_title="US Business & Social Intelligence Portal", layout="wide")

COLS = ["Business Name", "Website", "Email", "Phone", "LinkedIn", "Facebook", "Instagram", "Other Socials", "Verified", "Location"]


@st.cache_data(ttl=21600, max_entries=5, show_spinner=False)
def cached_discovery(industry, location, deep):
    from discovery import run_full_discovery
    return run_full_discovery(industry, location, deep_places=deep)


try:
    from verifier import enrich_batch
    from storage import save_businesses, query_vault, vault_stats
    from industries import INDUSTRY_TAXONOMY
    from states import STATE_HUBS
    from vault_view import render_vault_browser

    total_vault, social_vault, email_vault = vault_stats()

    st.title("🔎 US Business & Social Intelligence Portal")
    st.caption("All 50 U.S. States & Cities • All Business Categories • Contacts & Social Profiles")

    m1, m2, m3 = st.columns(3)
    m1.metric("Master Lead Vault (Saved Businesses)", f"{total_vault:,}")
    m2.metric("Businesses With Social Profiles", f"{social_vault:,}")
    m3.metric("Businesses With Emails", f"{email_vault:,}")

    st.divider()

    render_vault_browser()

    preset_cats = ["Custom Keyword..."] + [c.title() for c in INDUSTRY_TAXONOMY.keys()]
    state_presets = ["Custom City or State..."] + [s.title() for s in STATE_HUBS.keys()]

    p1, p2 = st.columns(2)
    with p1:
        selected_cat = st.selectbox("Quick Select U.S. Industry Category", preset_cats)
    with p2:
        selected_state = st.selectbox("Quick Select U.S. State (or enter a city below)", state_presets)

    c1, c2, c3, c4 = st.columns([2.2, 2.0, 1.3, 1.2])
    with c1:
        default_ind = "" if selected_cat == "Custom Keyword..." else selected_cat
        industry = st.text_input("Industry or Specific Keyword", value=default_ind, placeholder="e.g. Plumbing, Home Care, Dental, HVAC")
    with c2:
        default_loc = "" if selected_state == "Custom City or State..." else selected_state
        location = st.text_input("US State or City", value=default_loc, placeholder="e.g. Texas, FL, Austin, TX")
    with c3:
        scan_limit = st.selectbox("Deep Website Scan Cap", [250, 500, 1000, 2500], index=0)
    with c4:
        st.write("")
        st.write("")
        run = st.button("Search & Extract", type="primary", use_container_width=True)

    opt1, opt2, opt3 = st.columns(3)
    with opt1:
        deep_maps = st.checkbox("Deep Google Maps Pagination", value=False)
    with opt2:
        only_verified = st.checkbox("Only Show Leads with Email or Socials", value=False)
    with opt3:
        include_vault = st.checkbox("Merge Matching Leads from Master Vault", value=True)

    if run:
        if not industry or not location:
            st.warning("Please select or enter both an industry and a U.S. state or city.")
        else:
            with st.spinner("Searching Overture Maps, Google, NPI and web sources..."):
                cands, state_code, q_count, errs = cached_discovery(industry, location, deep_maps)

            all_sites = [c for c in cands if c.get("Website")]
            with_sites = all_sites[:scan_limit]
            rest = all_sites[scan_limit:]
            no_sites = [c for c in cands if not c.get("Website")]

            enriched = []
            if with_sites:
                bar = st.progress(0, text=f"Found {len(cands):,} businesses. Scanning {len(with_sites):,} websites...")
                enriched = enrich_batch(with_sites, lambda d, t: bar.progress(d / t, text=f"Scanned {d}/{t} websites..."))
                bar.empty()

            for ns in no_sites + rest:
                for k in ("Email", "LinkedIn", "Facebook", "Instagram", "Other Socials"):
                    ns.setdefault(k, "")
                ns["Verified"] = "Not Scanned" if ns.get("Website") else "Phone Only"

            final_records = enriched + no_sites + rest
            save_businesses(final_records, state_code=state_code, industry_tag=industry)

            if include_vault:
                loc_key = location.strip().lower()
                is_state = loc_key in STATE_HUBS or len(loc_key) == 2
                city = "" if is_state else location.split(",")[0].strip()
                vault_rows = query_vault(industry_tag=industry, state_code=state_code, location_text=location, city=city)
                seen_sites = {r["Website"] for r in final_records if r.get("Website")}
                seen_keys = {(r.get("Business Name", "").lower(), r.get("Phone", "")) for r in final_records}
                for vr in vault_rows:
                    site = vr.get("Website")
                    key = (vr.get("Business Name", "").lower(), vr.get("Phone", ""))
                    if site:
                        if site in seen_sites:
                            continue
                        seen_sites.add(site)
                    elif key in seen_keys:
                        continue
                    seen_keys.add(key)
                    final_records.append(vr)

            st.session_state["results"] = {
                "records": final_records,
                "industry": industry,
                "location": location,
                "errs": errs,
            }

    res = st.session_state.get("results")
    if res:
        df = pd.DataFrame(res["records"]).reindex(columns=COLS).fillna("")
        if only_verified:
            df = df[df["Verified"].isin(["Full Verified", "Email Found", "Socials Found"])]

        if df.empty:
            st.error("No businesses found. Check the warnings below or try a broader keyword.")
        else:
            n_email = int((df["Email"] != "").sum())
            n_social = int(((df["LinkedIn"] != "") | (df["Facebook"] != "") | (df["Instagram"] != "") | (df["Other Socials"] != "")).sum())
            n_phone = int((df["Phone"] != "").sum())
            st.success(f"Found {len(df):,} businesses for '{res['industry']}' in {res['location']} | {n_phone:,} phones | {n_email:,} emails | {n_social:,} with socials")
            st.dataframe(df, use_container_width=True, hide_index=True)

            safe = "".join(ch if ch.isalnum() else "_" for ch in f"{res['industry']}_{res['location']}").lower()
            st.download_button(
                f"⬇️ Download All {len(df):,} Leads (CSV)",
                df.to_csv(index=False).encode("utf-8"),
                f"{safe}_leads.csv",
                "text/csv",
            )

        if res.get("errs"):
            with st.expander("Discovery warnings"):
                for e in res["errs"]:
                    st.write(e)

except Exception as err:
    st.error(f"Diagnostic Alert ({type(err).__name__}): {err}")
    st.code(traceback.format_exc(), language="python")
