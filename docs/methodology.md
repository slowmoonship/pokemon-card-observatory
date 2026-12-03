# V0.3 source and publication policy

## Public ledger scope

We refetched the original fifteen Solana transactions independently from the platform API at finalized commitment. The initial specimen is one known Pokémon-linked Collector Crypt Core NFT. The release contains its mint, relevant signatures and slots, block times, integer native-USDC amounts, normalized event types, funding categories, and original calculations. It omits wallet identities, free-text memos and RPC responses. Discovery signatures are bounded and stored only where state recovery needs them.

An opening payment requires a successful original SPL Token transfer to the known payment sink and the corresponding signed wallet. An award and return each require a Core TransferV1 for the same mint and registered collection. The three transactions must share exactly one recognized memo role each. The award recipient and return authority must line up with the payment signer. The transfer’s inventory authority and return destination must match. Payouts must reconcile with the sink’s debit and recipient’s credit. Slot and block time must be chronological. Routed funding requires an exact incoming amount and offsetting outgoing amount within the same transaction. Direct recovery charts exclude that route and fees.

The address index only discovers candidates. Transactions are never inferred from a provider’s aggregate statistics. New verified data enter the published state after transaction-level checks. The watched cohort is one mint, and only successfully matched cycles qualify as verified awards for the activity and price charts. Days with no qualifying historical evidence are omitted. A measured zero in the last 24 hours requires a successful check and the requisite address-index coverage. Evidence and successful check timestamps are distinct. The lifecycle view can isolate the original five rounds. The legacy cadence metadata refers to local V0.2.1 tests, while GitHub uses a single fifteen-minute schedule.

Sources for independent decoding are the [Solana RPC and finality reference](https://solana.com/docs/rpc), [Metaplex Core transfer definition](https://github.com/metaplex-foundation/mpl-core/blob/main/clients/rust/src/generated/instructions/transfer_v1.rs), and [Collector Crypt's public protocol addresses](https://docs.collectorcrypt.com/official-addresses). The specific USDC settlement path is verifiable by the linked transactions. [Collector Crypt gacha API documentation](https://docs.collectorcrypt.com/gacha/api).

## Publication decisions

| Material | Release decision |
| --- | --- |
| Independently obtained on-chain facts | Narrow normalized projection cleared for this release. No provider response or vendor dataset redistribution. Facts and creative database content are distinct. [U.S. Copyright Office](https://www.copyright.gov/help/faq/faq-protect.html) |
| Original aggregates of the independently verified facts | Cleared within the defined cohort. The browser-generated cycle CSV projects the same approved on-chain facts as the public lifecycle JSON. Opening payment and payout sums cover one NFT and mix direct and routed funding. |
| Collector Crypt API, asset titles, estimates and feed figures | Withheld. The public build and jobs do not contact the vendor API. [Collector Crypt Terms of Service](https://collectorcrypt.com/terms-of-service) |
| PokéAPI focus-species names and classifications | Small attributed subset used for the research registry. The display adds attributed Japanese names and default-form species types for the same registry. The release includes the BSD-3-Clause notice. [PokéAPI CSV repository](https://github.com/PokeAPI/pokeapi/tree/master/data/v2/csv) |
| TCGdex or other third-party card master data | Withheld in this release, including scans, illustrations, grades and card-to-species joins. [TCGdex project license](https://github.com/tcgdex/cards-database/blob/master/LICENSE) |
| Pokémon brand and card images, cert numbers | Excluded. The field-station scenery was generated for SlowMoonShip. See [illustration provenance and briefs](ui-illustrations.md). |

## Automation and recovery

The one-mint check makes one request when the address index head has stayed unchanged. It uses the documented public endpoints and small per-run request and pagination limits. The public endpoints offer no production SLA. Source errors and loss of checkpoint coverage leave all previously verified facts in place and record a retained status. The site shows a stale condition on retention or after 45 minutes without a successful check. GitHub Pages deployments replace their complete static artifact; a failed deployment leaves the previous Pages artifact live.

The inspected checkpoint branch stores only a single JSON state with a strict schema, already normalized. Ephemeral RPC responses are processed in memory. No restricted source results, credential files, Notebook outputs, private reports, or raw warehouses enter Git, its state branch, the release or the Pages artifact. A broader research ingest would need an authorized restricted store. No such store is needed for the current release. The public archive recheck is independent of the fifteen-minute job. Local market aggregations share an inexpensive run because there is one small cohort. Static registry values update only when a reviewed code change is deployed.

[GitHub Pages workflow reference](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) · [GitHub token behavior](https://docs.github.com/en/actions/concepts/security/github_token)
