import pandas as pd
import streamlit as st
from engine import discover_businesses, enrich_batch

st.set_page_config(page_title="US Business & Social Search", layout="wide")

st.title("🔎 US Business & Social Intelligence Portal")
st.caption("High-speed multi-source U.S. discovery across OpenStreetMap, U.S. NPI Registry, and live web indexes")

col1, col2, col3 = st.columns([2, 2, 1])
with col1:
    industry = st.text_input("Industry or Keyword", placeholder="e.g. Roofing, Dental Clinic, Home Health, Logistics")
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
        with st.spinner("Discovering verified U.S. businesses across parallel engines..."):
            candidates, hub_count = discover_businesses(industry, location)

        if not candidates:
            st.error("No businesses found. Try a broader city or industry keyword.")
        else:
            bar = st.progress(0, text=f"Found {len(candidates)} businesses across {hub_count} hub(s). Extracting contacts & socials...")

            def update_bar(done, total):
                bar.progress(done / total, text=f"Enriched {done}/{total} websites...")

            results = enrich_batch(candidates, progress_callback=update_bar)
            bar.empty()

            df = pd.DataFrame(results)[
                ["Business Name", "Website", "Email", "Phone", "LinkedIn", "Facebook", "Instagram", "Location"]
            ]

            st.success(f"Extracted {len(df)} verified U.S. businesses for '{industry}' in {location}")
            st.dataframe(df, use_container_width=True, hide_index=True)

            csv = df.to_csv(index=False).encode("utf-8")
            st.download_button(
                "⬇️ Download Results (CSV)",
                data=csv,
                file_name=f"{industry}_{location}_leads.csv".replace(" ", "_").lower(),
                mime="text/csv",
            )
