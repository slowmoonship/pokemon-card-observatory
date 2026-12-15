# Renaiss player research · publication scope

## PRODUCT-FINAL · 2026-12-15 · current

This independent noncommercial fan site publishes verifiable historical facts, our statistics and individually matched catalogue illustrations. This editorial decision supersedes the older default exclusions below. Attribution records provenance and implies no license or endorsement. Respect source restrictions and access controls. Use the Japanese publisher’s pages as text links only. No raw Fair downloads, private caches, wallets, orders, certificates or provider responses are published by the three views.

| Class | Decision |
|---|---|
| A · projection | Recompute Sets 156–158 with scripts/bw_player.py from the verified SQLite catalogue, reviewed registry and private checkpoint. Publish counts, tier distribution, weighted shares, diversity, USD reference summaries and same-Set simulations. |
| B · interface | Both builds show the full species ranking, value and frequency tables, aggregate requests, dispatches, holdings, two separate Fanatics sales and the historical daily payment ledger. |
| C · art | Include project fan art, [PokéAPI portraits](https://github.com/PokeAPI/sprites) and matched catalogue faces. Artist, page, URL, dimensions and digest are in config/faces.json. Portrait source and digest are in config/portraits.json. Original art is documented in docs/ui-illustrations.md. |
| D · missing | Missing editions, exact physical printings, slab photos, closed cash proceeds, delivery, service fees and sufficient sales history remain unknown. No forecast or cross-Set 1,000-draw assumption. |
| E · alternatives | Use TCGdex, Limitless, Pokémon TCG API, PennySleeve and DexiCards references where matched. Keep the S8a-P 014/025 publisher link without embedding the restricted scan. |

### Public fields

* Chain fields remain digest-pinned in web/binance-statistics.json. The build replaces its legacy windows with web/player.json. History rows include date, missing, draws, transactions, batches, gasWei and debitUSDT. Keep the previous verified cutoff on failed refresh.
* Windows include draws, assets, matchedAssets, versions, identified, unknown, tiers, fixed and observed K/PDI, effectiveSpecies, top10Share, asOf, requested, multiSlots, repeatTokens, cards, species, values, experiments, book and independent comparison sales (date, minor, url).
* Values include count, min, max, mean, quantiles, histogram and top8Share. Book includes costCents, ratio, probabilities and meanShortfall. Experiments include trials, mean, sd, quantiles, histogram, thresholdShare, meanShortfall, mc95 and upperHit.
* Species include id, names, count, share, appearance, assets, versions, values, card group keys, held, requested, dispatch and inventory. Card groups include key, printing, name, names, series, number, language, year, grade, score, variant, rarity, species, count, share, value, range, source and face (src, page, artist, width, height). Portraits map public dex IDs to local images. FX includes date and gasUSD. Flows include unknownTop10, codedTop10, sharedExits and sharedReturns.

Send the page URL and card number or dex ID to [slowmoonship](https://github.com/slowmoonship). Verify the source, remove the entry or replace its file and digest, rebuild and check the affected rank and detail before publication. Report the resolution on the original thread.

## Historical Binance V1 review · 2026-12-13

This editorial assessment replaces the narrower R5 selection below for the three new views. It covers the existing manually archived sold-out Sets 156–158 and separately collected public chain observations. It records what the project proposes to release for review. No platform or publisher endorsement or new license has been obtained.

| Field | Candidate scope | Basis and limits |
|---|---|---|
| Historical species counts and shares | Top ten by appearances, ten highest and ten lowest positive fractional shares, by Set and pooled. Include names, Pokédex ID, distinct NFT and edition counts, and the two denominators. | Our classification and fractional allocation. Only selected rows, excluding asset identifiers and draw order. Shares can reveal small counts. |
| Card frequency and rank | Pooled top and bottom ten. Edition name, language, series, year, number, species, historical grade label, rarity where verified, count, share and text source link. | Limited factual comparisons of identified editions. Single-Set grade tables and full cross-tabs would reveal more of the lineup and remain private. |
| PDI, concentration and effective species | Both PDI ranges, identified and unknown slots, K, zero-count species, top-ten share, effective species. | Original calculations. The uniform reference carries no claim about expected platform rules. |
| Reference values | Four rounded percentages relative to the window mean. | These disclose distribution shape and approximate counts without a currency scale or an edition-to-price mapping. Exact values, extrema, percentiles, monetary histograms and value rankings remain private pending approval. |
| Probability research | Original formulas, rounded single-Set A/S hit probabilities for 10 and 100 draws, earlier paired AR observations. | No ordered draws, precise payouts, 1000-draw crossover assumptions or financial predictions. |
| Chain observations | Contract and pack identifiers, time and block bounds, daily transaction, batch and draw counts, historical unit debit, gas, NFT mints, burns, supply and sample holder aggregates. | Independent public chain measurements. No holder lists, provider responses or raw user-level data. Includes daily payer counts, debits, machine ID deltas, aggregate inventory and vault balances, shared redemption requests, dispatches, cancellations, fee totals and a bounded cross-channel payout sample. Excludes wallet addresses, order IDs, player attributions, delivery or BW cash recovery claims. |
| Scans and photographs | Text links only. | No public embedding, cached copies, redistribution, or social image reuse has been cleared for these candidates. |

[Renaiss Terms §§4.2, 4.6 and 10](https://www.renaiss.xyz/terms) restrict platform use, prohibit unapproved automated extraction and reserve intellectual property. We distinguish original calculations and limited factual reporting from copying the underlying compilation. This distinction does not grant collection rights. Seek written confirmation separately for retention, low-frequency archival, broader derived rankings, frozen amounts, downloads and licensed images. No polling or new Fair bulk download is enabled.

[TCGdex terms](https://www.tcgdex.net/terms-and-conditions) describe site content under CC BY-SA 4.0 and separately identify the Pokémon Company as licensor for card information and images. The [database repository license](https://github.com/tcgdex/cards-database#licenses) does not resolve downstream artwork rights. The [Japanese policy](https://www.pokemon-card.com/policy.html) calls for text links. The [English terms](https://www.pokemon.com/us/terms-of-use/) provide no confirmed basis here for hosting scans. Historical mirrors and slab photos require separate clearance. A working image URL and noncommercial use alone provide no evidence of that clearance.

## Historical R5 decision · retained for comparison

Reviewed on 2026-12-08 for the player-facing candidate. This is an editorial release of selected facts and original research. The historical scope is the three sold-out Binance Wallet × Renaiss sets 156–158, observed on December 6, 2026 UTC.

| Decision | Candidate display | Basis |
|---|---|---|
| A · Issue facts | Eight confirmed catalogue editions and one CP6 profile whose pool printing is unresolved. Names, printed numbers, languages, series, independently checked dates and publisher rarity where verified. | Small selection of independently checked facts, restated in our own words. Official issuer pages are linked as text. |
| A · Chain and replay | Set IDs, slot totals, formation times, public BNB Chain commitments and block anchor. The replay count and result cover the published witnesses. | Archived chain reads and original verification results. Full formation was reproduced for Set 156. The other two formation paths and individual key rotations have narrower evidence. |
| A · Original research | Without-replacement formula, editorial analysis, rounded whole-percentage paired AR shares and A/S hit probabilities, coarse tier summary. | Calculated from the three existing manually archived pools. The combined A/S series can imply the combined A/S slot count when paired with the denominator. It does not disclose tier-by-tier counts, slot identities, draw order or reference values. The two-card AR statistic combines the editions without releasing their individual counts. |
| B · Grading and auctions | A few independently reported auction dates, grades and factual comparisons with source links. PSA lookup link and registry interpretation. | Individual public event facts and original commentary. Provider pages retain their auction amounts, images and population tables. Historical platform grade-to-asset mappings are outside this scope. |
| B · Selected pool observations | Presence of the nine examples in the named pools, the two featured AR editions in tier C and qualitative reference-value findings. | Small original study with independently checked card identities. CP6 is presented at catalogue level. |
| C · Review pending | Exact reference amounts or distribution, complete tier counts and precise cross-tabs, third-party sales or population numbers, aggregate files, source data retention, automatic retrieval, original roster redistribution and any new character artwork. | Separate platform and third-party scopes for collection and reuse. The existing site character assets remain in their established placements. The new routes use CSS-only sleeves and the existing site header. |
| D · Excluded | Frozen responses, full lineups, asset mappings, certificates and slab images, raw draw material, card scans, price database copies, insufficiently sourced market figures and guessed CP6 printing. | No publication basis or inadequate evidence. A file format change does not change the decision. |

No Renaiss research downloads or new network refresh paths ship with this candidate. The public build validates the editorial payload against its field list and only copies the approved static files. Existing public datasets retain their own publication reviews.

- [Renaiss Terms · §§4.2, 4.6, 10](https://www.renaiss.xyz/terms) and [Fair verifier documentation](https://github.com/Renaiss-Protocol/renaiss-fair/tree/2693a0a178b1d48a1946f4699c0d969c71bf90b4). The MIT notice applies to the verifier code. This review draws no bulk collection or redistribution permission from it.
- [Pokémon Card Game site policy](https://www.pokemon-card.com/policy.html) and [U.S. Copyright Office Circular 33](https://www.copyright.gov/circs/circ33.pdf). The editorial decision distinguishes isolated facts from publisher presentation, photographs, artwork and compiled sources.
- [Fanatics Collect Terms · §4.4](https://support.fanaticscollect.com/en_us/terms-of-use-r11C70QTge) and [Collectors User Agreement · §4](https://app.collectors.com/collectorsuseragreement). The site links the few cited lots and the grader’s lookup. It does not copy their photographs, price tables or grading registry.
- [Renaiss Index Terms](https://index.renaissos.com/terms). The price index is a different source with its own reuse rules. This candidate uses no Index dataset.
