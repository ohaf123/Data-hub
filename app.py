import traceback
import pandas as pd
import streamlit as st

st.set_page_config(page_title="US Business & Social Search v4.0", layout="wide")
st.title("🔎 US Business & Social Intelligence Portal (v4.0)")

try:
    from engine import discover_businesses
    from enricher import enrich_batch

    c1, c2, c3 = st.columns([2, 2, 1])
    with c1:
        industry = st.text_input("Single Keyword or Industry", placeholder="e.g. IT, Dental, Roofing, Marketing, Legal")
    with c2:
        location = st.text_input("US City or Full State", placeholder="e.g. Austin, TX or Texas or TX")
    with c3:
        st.write("")
        st.write("")
        run = st.button("Search Businesses", type="primary", use_container_width=True)

    if run:
        if not industry or not location:
            st.warning("Enter both a keyword/industry and a US city or state.")
        else:
            with st.spinner("Running AI keyword expansion & parallel multi-source discovery..."):
                cands, hubs = discover_businesses(industry, location)
            if not cands:
                st.error("No matches found. Try a broader city or keyword.")
            else:
                bar = st.progress(0, text=f"Found {len(cands)} unique sites across {hubs} hub(s). Running 120-worker deep verification...")
                res = enrich_batch(cands, lambda d, t: bar.progress(d / t, text=f"Verified {d}/{t} websites..."))
                bar.empty()
                df = pd.DataFrame(res)[["Business Name", "Website", "Email", "Phone", "LinkedIn", "Facebook", "Instagram", "Other Socials", "Verified", "Location"]]
                st.success(f"Extracted & verified {len(df)} unique U.S. businesses for '{industry}' in {location}!")
                st.dataframe(df, use_container_width=True, hide_index=True)
                st.download_button("⬇️ Download Verified CSV", df.to_csv(index=False).encode(), f"{industry}_{location}_v4.csv".replace(" ", "_").lower(), "text/csv")

except Exception as err:
    st.error(f"Diagnostic Alert ({type(err).__name__}): {err}")
    st.code(traceback.format_exc(), language="python")
