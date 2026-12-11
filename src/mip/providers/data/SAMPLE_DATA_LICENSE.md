# Sample Dataset Licence & Provenance

The bundled `sample_dataset.json` is a **100% synthetic** Print-on-Demand (POD) and e-commerce demonstration dataset created specifically for MIP.

- **Licence:** Apache-2.0 / CC0-1.0 (Public Domain Dedication)
- **Provenance:** Synthetic time-series (`synthetic_sample_v2`, 8 series / 153 monthly points) — zero scraped, proprietary, or third-party copyrighted data.
- **Archetypes Included:** `Seasonal` (`halloween gothic t-shirt`), `Evergreen` (`minimalist coffee mug`), `Emerging` (`botanical wall art`, `botanical wall art prints`), `Rising` (`minimalist botanical wall art`), `Declining` (`fidget spinner vintage`), `Event-driven` (`solar eclipse poster`), and `Unclassified` (`new ceramic vase`, `< 10` points).
- **v1 → v2 Upgrade Compatibility:** Preserves the 5 `synthetic_sample_v1` tail observations for `botanical wall art` and `minimalist coffee mug` so re-seeding an existing `v1` database adds historical points idempotently without duplicate topics or overlapping revisions.
