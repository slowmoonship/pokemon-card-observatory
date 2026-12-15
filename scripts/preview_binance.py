"""Prepare a separate owner-only directory for the local research preview."""
import argparse
import os
from pathlib import Path
import shutil

from prepare import ROOT, prepare, PRIVATE_ART


def preview(research, destination):
    if destination.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("local research output must be outside the repository")
    if research.name != "binance-research.json" or not research.is_file():
        raise ValueError("supply the output from binance_analysis.py")
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    prepare(ROOT / "config/seed.json", destination)
    for name in (*PRIVATE_ART, "illustrations.js", "binance-statistics.json"):
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/"web"/name, target)
    shutil.copyfile(research, destination / research.name)
    for suffix in ("js", "css"):
        addon = Path(__file__).with_name(f"bw_faces.{suffix}")
        shutil.copyfile(addon, destination / addon.name)
    index = destination / "index.html"
    markup = index.read_text().replace("</head>", '<link rel="stylesheet" href="./bw_faces.css">\n</head>')
    markup = markup.replace('<span class="lab-mark"></span>',
                            '<span class="lab-mark"><img src="./assets/slowbro-mark.webp" alt="" width="43" height="43"></span>')
    index.write_text(markup.replace('<body class="observatory">',
                                    '<body class="observatory" data-research="local">'))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("research", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    preview(args.research, args.destination)
