import traceback
import pandas as pd
import streamlit as st

st.set_page_config(page_title="US Bulk Business & Social Portal", layout="wide")
st.title("🔎 US Bulk Business & Social Intelligence Portal")

try:
    from engine import discover_businesses
    from enricher import enrich_batch

    c1, c2, c3, c4 = st.columns([2, 2, 1.3, 1])
    with c1:
        industry = st.text_input("Industry or Single Keyword", placeholder="e.g. Restaurant, Dental, IT, Construction")
    with c2:
        location = st.text_input("US State or City", placeholder="e.g. Texas, California, FL, Austin, TX")
    with c3:
        enrich_cap = st.selectbox("Deep Social Scan Limit", [250, 500, 1000, 2500], index=1)
    with c4:
        st.write("")
        st.write("")
        run = st.button("Bulk Search", type="primary", use_container_width=True)

    if run:
        if not industry or not location:
            st.warning("Enter both an industry and a US state or city.")
        else:
            with st.spinner("Running state-wide spatial & directory sweep (up to 15,000 records)..."):
                cands, hubs = discover_businesses(industry, location)

            if not cands:
                st.error("No matches found. Try a broader keyword or state.")
            else:
                raw_df = pd.DataFrame(cands)
                st.info(f"Stage 1 Complete: Discovered **{len(raw_df):,} unique U.S. businesses** across {hubs} hub(s).")
                st.download_button(
                    f"⬇️ Instant Download All {len(raw_df):,} Raw Leads (CSV)",
                    raw_df.to_csv(index=False).encode(),
                    f"{industry}_{location}_raw_{len(raw_df)}.csv".replace(" ", "_").lower(),
                    "text/csv",
                )

                with_sites = [c for c in cands if c.get("Website")][:enrich_cap]
                if with_sites:
                    bar = st.progress(0, text=f"Stage 2: Deep-scanning {len(with_sites)} websites with 180 parallel workers...")
                    enriched = enrich_batch(with_sites, lambda d, t: bar.progress(d / t, text=f"Verified {d}/{t} websites..."))
                    bar.empty()

                    df = pd.DataFrame(enriched)[["Business Name", "Website", "Email", "Phone", "LinkedIn", "Facebook", "Instagram", "Other Socials", "Verified", "Location"]]
                    st.success(f"Stage 2 Complete: Extracted emails & socials for {len(df):,} websites!")
                    st.dataframe(df, use_container_width=True, hide_index=True)
                    st.download_button(
                        f"⬇️ Download Enriched Social & Email Leads ({len(df):,} CSV)",
                        df.to_csv(index=False).encode(),
                        f"{industry}_{location}_enriched.csv".replace(" ", "_").lower(),
                        "text/csv",
                    )

except Exception as err:
    st.error(f"Diagnostic Alert ({type(err).__name__}): {err}")
    st.code(traceback.format_exc(), language="python")
