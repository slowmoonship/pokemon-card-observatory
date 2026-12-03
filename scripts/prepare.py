"""Build Pages exclusively from reviewed static files and validated public facts."""
import argparse
from pathlib import Path
import shutil
from ledger import CONTRACTS, ROOT, export, load, validate

PUBLIC_FILES = (
    "index.html", "methodology.html", "styles.css", "app.js", "social.js", "datasets.js",
    "species.js", "illustrations.js", "cohort.js", "assets/research-pond.webp",
    "assets/study-room.webp", "assets/collection-room.webp", "assets/archive-room.webp",
)
COHORT_SUFFIXES = {".json", ".csv", ".md", ".txt", ".parquet"}


def copy_cohort(destination):
    source = ROOT / "web" / "cohort"
    copied = []
    if not source.exists():
        return copied
    for path in sorted(item for item in source.rglob("*") if item.is_file()):
        if path.name != "SHA256SUMS" and (path.suffix.lower() not in COHORT_SUFFIXES or "private" in path.parts):
            raise ValueError("unexpected cohort artifact")
        relative = Path("cohort") / path.relative_to(source)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        copied.append(relative.as_posix())
    return copied


def prepare(state_file, destination):
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("Pages output must be a fresh directory")
    state = validate(load(state_file), load(ROOT / "config/cohort.json"))
    species = load(ROOT / "config/species.json")
    keys = {"id", "en", "zh", "generation", "group", "eevee_family"}
    if len(species) != 21 or len({row["id"] for row in species}) != len(species):
        raise ValueError("unexpected focus registry")
    for row in species:
        if set(row) != keys or row["group"] not in {"ordinary","legendary","mythical"}:
            raise ValueError("unexpected species payload")
    for name in PUBLIC_FILES:
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "web" / name, path)
    export(state, destination / "data", species)
    shutil.copyfile(ROOT / "docs/POKEAPI-LICENSE.md", destination / "POKEAPI-LICENSE.md")
    copied = copy_cohort(destination)
    allowed = {*PUBLIC_FILES, "POKEAPI-LICENSE.md", *copied} | {f"data/{key}.json" for key in CONTRACTS}
    if {p.relative_to(destination).as_posix() for p in destination.rglob("*") if p.is_file()} != allowed:
        raise ValueError("unexpected deployment artifact")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path, default=ROOT / "config/seed.json")
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    prepare(options.state, options.out)
