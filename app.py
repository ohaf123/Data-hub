import traceback
import pandas as pd
import streamlit as st

st.set_page_config(page_title="US Business & Social Intelligence Portal", layout="wide")

try:
    from discovery import run_full_discovery
    from verifier import enrich_batch
    from storage import save_businesses, query_vault, vault_stats
    from industries import INDUSTRY_TAXONOMY
    from states import STATE_HUBS

    total_vault, social_vault, email_vault = vault_stats()

    st.title("🔎 US Business & Social Intelligence Portal")
    st.caption("All 50 U.S. States & Cities • All Business Categories • Verified Contacts & Social Profiles")

    m1, m2, m3 = st.columns(3)
    m1.metric("Master Lead Vault (Saved Businesses)", f"{total_vault:,}")
    m2.metric("Verified Social Profiles Stored", f"{social_vault:,}")
    m3.metric("Verified Emails Stored", f"{email_vault:,}")

    st.divider()

    preset_cats = ["Custom Keyword..."] + [c.title() for c in INDUSTRY_TAXONOMY.keys()]
    state_presets = ["Custom City or State..."] + [s.title() for s in STATE_HUBS.keys()]

    p1, p2 = st.columns(2)
    with p1:
        selected_cat = st.selectbox("Quick Select U.S. Industry Category", preset_cats)
    with p2:
        selected_state = st.selectbox("Quick Select U.S. State (or enter a specific city below)", state_presets)

    c1, c2, c3, c4 = st.columns([2.2, 2.0, 1.3, 1.2])
    with c1:
        default_ind = "" if selected_cat == "Custom Keyword..." else selected_cat
        industry = st.text_input("Industry or Specific Keyword", value=default_ind, placeholder="e.g. Plumbing, Home Care, IT, Restaurant, Dental, HVAC")
    with c2:
        default_loc = "" if selected_state == "Custom City or State..." else selected_state
        location = st.text_input("US State or City", value=default_loc, placeholder="e.g. Texas, California, FL, Austin, TX")
    with c3:
        scan_limit = st.selectbox("Deep Social Scan Cap", [250, 500, 1000, 2500], index=2)
    with c4:
        st.write("")
        st.write("")
        run = st.button("Search & Extract", type="primary", use_container_width=True)

    opt1, opt2, opt3 = st.columns(3)
    with opt1:
        deep_maps = st.checkbox("Deep Google Maps Pagination (Pages 1–3)", value=True)
    with opt2:
        only_verified = st.checkbox("Filter: Only Show Leads with Email or Socials", value=False)
    with opt3:
        include_vault = st.checkbox("Merge Matching Leads from Master Vault", value=True)

    if run:
        if not industry or not location:
            st.warning("Please select or enter both an industry and a U.S. state or city.")
        else:
            with st.spinner("Sweeping Google Maps, Google Search, OpenStreetMap, NPI & Web Indexes..."):
                cands, state_code, q_count, errs = run_full_discovery(industry, location, deep_places=deep_maps)

            with_sites = [c for c in cands if c.get("Website")][:scan_limit]
            no_sites = [c for c in cands if not c.get("Website")]

            enriched = list()
            if with_sites:
                bar = st.progress(0, text=f"Discovered {len(cands):,} unique leads across {q_count} queries. Deep-scanning {len(with_sites)} websites with 180 workers...")
                enriched = enrich_batch(with_sites, lambda d, t: bar.progress(d / t, text=f"Verified {d}/{t} websites for emails & socials..."))
                bar.empty()

            for ns in no_sites:
                ns.update({"Email": "", "LinkedIn": "", "Facebook": "", "Instagram": "", "Other Socials": "", "Verified": "Phone Only"})

            final_records = enriched + no_sites
            save_businesses(final_records, state_code=state_code, industry_tag=industry)

            if include_vault:
                vault_rows = query_vault(industry_tag=industry, state_code=state_code, location_text=location)
                seen_sites = {r["Website"] for r in final_records if r.get("Website")}
                for vr in vault_rows:
                    if vr["Website"] and vr["Website"] not in seen_sites:
                        final_records.append(vr)
                        seen_sites.add(vr["Website"])

            if not final_records:
                st.error("No businesses found. Verify your SERPER_API_KEY in Streamlit Secrets or try a broader keyword.")
            else:
                df = pd.DataFrame(final_records)[
                    ["Business Name", "Website", "Email", "Phone", "LinkedIn", "Facebook", "Instagram", "Other Socials", "Verified", "Location"]
                ]
                if only_verified:
                    df = df[df["Verified"].isin(["Full Verified", "Socials Found"])]

                st.success(f"Extracted **{len(df):,} verified U.S. businesses** for '{industry}' in {location} (saved to Master Vault)")
                st.dataframe(df, use_container_width=True, hide_index=True)

                st.download_button(
                    f"⬇️ Download All {len(df):,} Leads (CSV)",
                    df.to_csv(index=False).encode("utf-8"),
                    f"{industry}_{location}_verified_leads.csv".replace(" ", "_").lower(),
                    "text/csv",
                )

except Exception as err:
    st.error(f"Diagnostic Alert ({type(err).__name__}): {err}")
    st.code(traceback.format_exc(), language="python")
