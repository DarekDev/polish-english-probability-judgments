"""Check the published aggregate and reconstructed human benchmarks from the authors' OSF exports."""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean

from analyze import abs_mean, bootstrap, interval, pair_workbook, workbook


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wide", type=Path)
    parser.add_argument("long", type=Path)
    parser.add_argument("stimuli", type=Path)
    args = parser.parse_args()
    with args.stimuli.open() as file:
        items = list(csv.DictReader(file))
    ids = [row["id"] for row in items]
    with args.long.open(encoding="utf-8-sig") as file:
        source = {row["ID_part"]: row for row in csv.DictReader(file)}
    attentive = {pid: row for pid, row in source.items() if row["netflix"] == "1"}
    proficient = {pid for pid, row in attentive.items() if int(row["proficiency"]) >= 5}
    en, pl = pair_workbook(workbook(args.wide, ids), args.long, ids)
    assert set(en) == set(pl) == proficient
    deltas = [mean(pl[participant][item] - en[participant][item] for participant in en) for item in ids]
    published = [float(row["human_pl"]) - float(row["human_en"]) for row in items]
    print(json.dumps({
        "long_export_participants": len(source),
        "pass_attention": len(attentive),
        "pass_attention_and_proficiency": len(proficient),
        "matched_records_per_language": len(en),
        "published_gap_pp": abs_mean(published),
        "reconstructed_gap_pp": abs_mean(deltas),
        "reconstructed_human_95pct_pp": interval(abs_mean(sample) for sample in bootstrap(en, pl, ids)),
    }, indent=2))


if __name__ == "__main__":
    main()
