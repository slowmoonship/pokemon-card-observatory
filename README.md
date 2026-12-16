# Pokémon Card Observatory

An independent noncommercial fan observatory maintained by slowmoonship. The three player views cover historical packs, Pokémon and aggregate activity. See [current publication scope](docs/renaiss-publication.md) for editorial decisions, sources and corrections.

[Open the observatory](https://slowmoonship.github.io/pokemon-card-observatory/) · [Data methodology](docs/methodology.md) · [Research graphic exports](reports/social/README.md)

The legacy V0.3 archive follows one independently verified Solana Core NFT. Its historical seed contains five matched opening, award and buyback cycles. The site also includes a 21-species focus registry. The market view reports observed cohort activity. Platform volume, reference valuations and market rankings are unavailable in this release.

## Run from a clean clone

Python 3.10 or newer is sufficient. The release includes selected catalogue references, portraits and their source manifests. No frontend packages are required.

```bash
python3 -B -m unittest discover -s tests
python3 -B scripts/prepare.py --out _site
python3 -m http.server 8000 --directory _site
```

To run a bounded online check, copy the reviewed seed into a working state file and use a fresh output directory.

```bash
cp config/seed.json /tmp/pco-public-state.json
python3 -B scripts/ledger.py --state /tmp/pco-public-state.json --out /tmp/pco-public-contracts
```

GitHub Actions builds the Pages artifact directly. The public `obs-state` branch stores only allowlisted on-chain facts and the cursor. It is restored on each run. The proposed Pages schedule is daily at 02:00 UTC, subject to GitHub queueing and Solana public endpoint availability. Binance aggregates are verified independently from `binance-state`. See the [operations guide](docs/operations.md) for activation and recovery. The weekly archive workflow independently rechecks the original signatures. It neither queries the vendor nor broadens the cohort.

For the V1.1.0 five-pack candidate data pipeline, deterministic update entry, candidate public state and release/recovery steps, see the [five-pack operations guide](docs/core-operations-v1.1.md).

## Attribution and disclaimer

Pokémon names are used to identify the subject of the research. Pokémon and related marks belong to their respective owners. SlowMoonShip is independent and unaffiliated with Nintendo, The Pokémon Company, Collector Crypt or their partners. The field-station scenery is original AI-generated artwork. [Illustration provenance and briefs](docs/ui-illustrations.md). Species reference fields are attributed to [PokéAPI](https://github.com/PokeAPI/pokeapi/tree/master/data/v2/csv). [BSD-3-Clause notice](docs/POKEAPI-LICENSE.md).

The site is for research. A matched case study cannot estimate a player’s odds or represent platform market prices. This website does not sell packs, connect wallets or execute transactions.
