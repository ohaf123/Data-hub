import random
from states import STATE_HUBS
from industries import INDUSTRY_TAXONOMY
from discovery import run_full_discovery
from verifier import enrich_batch
from storage import save_businesses, vault_stats

def harvest_cycle(batches=3):
    all_states = list(STATE_HUBS.keys())
    all_industries = list(INDUSTRY_TAXONOMY.keys())

    for i in range(batches):
        state = random.choice(all_states).title()
        industry = random.choice(all_industries).title()
        print(f"[Batch {i+1}/{batches}] Harvesting {industry} in {state}...")

        cands, state_code, _, _ = run_full_discovery(industry, state, deep_places=False)
        with_sites = [c for c in cands if c.get("Website")][:400]
        no_sites = [c for c in cands if not c.get("Website")]

        enriched = enrich_batch(with_sites) if with_sites else list()
        for ns in no_sites:
            ns.update({"Email": "", "LinkedIn": "", "Facebook": "", "Instagram": "", "Other Socials": "", "Verified": "Phone Only"})

        saved = save_businesses(enriched + no_sites, state_code=state_code, industry_tag=industry)
        print(f"Saved {saved} records for {industry} in {state}.")

    total, socials, emails = vault_stats()
    print(f"Master Vault Totals -> Businesses: {total:,} | Socials: {socials:,} | Emails: {emails:,}")

if __name__ == "__main__":
    harvest_cycle(batches=4)
