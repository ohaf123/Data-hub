import traceback
import pandas as pd
import streamlit as st

st.set_page_config(page_title="US Business & Social Search", layout="wide")
st.title("🔎 US Business & Social Intelligence Portal")

try:
    from engine import discover_businesses, enrich_batch

    c1, c2, c3 = st.columns([2, 2, 1])
    with c1:
        industry = st.text_input("Industry or Keyword", placeholder="e.g. Roofing, Dental Clinic, Home Health")
    with c2:
        location = st.text_input("US City or State", placeholder="e.g. Austin, TX or Texas or TX")
    with c3:
        st.write("")
        st.write("")
        run = st.button("Search Businesses", type="primary", use_container_width=True)

    if run:
        if not industry or not location:
            st.warning("Enter both an industry and a US city or state.")
        else:
            with st.spinner("Querying OpenStreetMap, US NPI Registry & Live Web..."):
                cands, hubs = discover_businesses(industry, location)
            if not cands:
                st.error("No matches found. Try a broader city or industry.")
            else:
                bar = st.progress(0, text=f"Found {len(cands)} businesses across {hubs} hub(s)...")
                res = enrich_batch(cands, lambda d, t: bar.progress(d / t, text=f"Enriched {d}/{t}..."))
                bar.empty()
                df = pd.DataFrame(res)[["Business Name", "Website", "Email", "Phone", "LinkedIn", "Facebook", "Instagram", "Other Socials", "Location"]]
                st.success(f"Extracted {len(df)} verified U.S. businesses!")
                st.dataframe(df, use_container_width=True, hide_index=True)
                st.download_button("⬇️ Download CSV", df.to_csv(index=False).encode(), f"{industry}_{location}.csv".replace(" ", "_").lower(), "text/csv")

except Exception as err:
    st.error(f"Diagnostic Alert ({type(err).__name__}): {err}")
    st.code(traceback.format_exc(), language="python")
