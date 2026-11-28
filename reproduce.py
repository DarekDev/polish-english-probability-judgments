"""Reproduce the Spectrograph filing contrast from 580 observed responses."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from statistics import correlation, mean

HERE = Path(__file__).resolve().parent
STUDY = HERE.parent
FIELDS = (
    "timestamp", "started_utc", "model", "model_id", "request_id", "phrase_pair", "language",
    "wording", "phrase", "response", "probability_pct", "analysis_arm", "paired_gap_pp",
)
BOOTSTRAP_SEED = 261129
BOOTSTRAP_DRAWS = 10000
SENSITIVITY_THRESHOLDS_PP = (3, 5, 10)


def item_bootstrap_95pct(values):
    """Resample complete phrase-level values in the supplied item order."""
    rng = Random(BOOTSTRAP_SEED)
    replicates = sorted(mean(rng.choices(values, k=len(values))) for _ in range(BOOTSTRAP_DRAWS))
    return [replicates[int((len(replicates) - 1) * q)] for q in (0.025, 0.975)]


def generate_telemetry(study_root, output):
    records = []
    queues = sorted(study_root.glob("*-queue.json"))
    for queue in queues:
        model = queue.name.removesuffix("-queue.json")
        cells = json.loads(queue.read_text())
        answers = {file.stem: json.loads(file.read_text())
                   for file in (study_root / "results" / model / "completed").glob("*.json")}
        assert len(cells) == len(answers) == 116
        assert {cell["id"] for cell in cells} == set(answers)
        for cell in cells:
            answer = answers[cell["id"]]
            assert answer["state"] == "saved" and answer["id"] == cell["id"]
            language, wording, pair = cell["language"], cell["wording"], cell["item"]
            is_paired_row = language == "pl"
            records.append({
                "timestamp": answer["finished_utc"], "started_utc": answer["started_utc"],
                "model": model, "model_id": answer["model"], "request_id": cell["id"],
                "phrase_pair": pair, "language": language, "wording": wording,
                "phrase": cell["phrase"], "response": answer["raw_response"],
                "probability_pct": answer["value"],
                "analysis_arm": {"a": "survey_header", "b": "explicit"}[wording] if is_paired_row else "component",
                "paired_gap_pp": abs(answer["value"] - answers[f"{wording}-en-{pair}"]["value"])
                if is_paired_row else "",
            })
    records.sort(key=lambda row: (row["timestamp"], row["model"], row["request_id"]))
    with output.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)


def calculate(path):
    with path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 580
    assert len({(row["model"], row["request_id"]) for row in rows}) == len(rows)
    assert [row["timestamp"] for row in rows] == sorted(row["timestamp"] for row in rows)
    assert len({row["timestamp"] for row in rows}) > 500
    counts = Counter((r["model"], r["wording"], r["language"]) for r in rows)
    assert len(counts) == 20 and set(counts.values()) == {29}
    groups = defaultdict(dict)
    for row in rows:
        reading = float(row["probability_pct"])
        assert row["started_utc"] <= row["timestamp"] and 0 <= reading <= 100
        groups[row["phrase_pair"], row["model"], row["wording"]][row["language"]] = row
    arm = defaultdict(list)
    by_item = {}
    for (item, model, wording), readings in groups.items():
        english, polish = readings["en"], readings["pl"]
        gap = abs(float(english["probability_pct"]) - float(polish["probability_pct"]))
        assert not english["paired_gap_pp"] and english["analysis_arm"] == "component"
        assert gap == float(polish["paired_gap_pp"])
        assert polish["analysis_arm"] == {"a": "survey_header", "b": "explicit"}[wording]
        arm[wording].append(gap)
        by_item.setdefault(item, {}).setdefault(model, {})[wording] = gap
    assert len(by_item) == 29 and all(len(models) == 5 for models in by_item.values())
    # Sort to make the bootstrap invariant to CSV row order within an item.
    deltas = [mean(m["a"] - m["b"] for m in by_item[item].values()) for item in sorted(by_item)]
    band = item_bootstrap_95pct(deltas)
    leave_one_out = [mean(deltas[:i] + deltas[i+1:]) for i in range(len(deltas))]
    result = {
        "timestamped_calls": len(rows), "paired_items": len(deltas),
        "survey_header_pp": mean(arm["a"]), "explicit_pp": mean(arm["b"]),
        "estimate_pp": mean(deltas), "item_bootstrap_95pct_pp": band,
        "item_bootstrap_draws": BOOTSTRAP_DRAWS, "item_bootstrap_seed": BOOTSTRAP_SEED,
        "leave_one_item_out_pp": [min(leave_one_out), max(leave_one_out)],
        "sha256": sha256(path.read_bytes()).hexdigest(),
    }
    assert abs(result["estimate_pp"] - (mean(arm["a"]) - mean(arm["b"]))) < 1e-12
    return result



def ranks(values):
    """Return midranks for observations tied at a rating."""
    return [sum(other < value for other in values) + (sum(other == value for other in values) + 1) / 2
            for value in values]


def secondary(telemetry, paired_csv):
    with telemetry.open(encoding="utf-8", newline="") as file:
        observed = {(row["model"], row["wording"], row["phrase_pair"], row["language"]):
                    float(row["probability_pct"]) for row in csv.DictReader(file)}
    with paired_csv.open(encoding="utf-8", newline="") as file:
        pairs = list(csv.DictReader(file))
    assert len(pairs) == 290
    seen = set()
    panels = defaultdict(dict)
    human = {}
    phrases = {}
    for row in pairs:
        model, item, wording = row["model"], row["item"], row["wording"]
        assert (model, item, wording) not in seen
        seen.add((model, item, wording))
        responses = tuple(float(row[f"model_{language}"]) for language in ("en", "pl"))
        assert responses == tuple(observed[model, wording, item, language] for language in ("en", "pl"))
        reference = tuple(float(row[f"human_{language}"]) for language in ("en", "pl"))
        assert human.setdefault(item, reference) == reference
        labels = (row["phrase_en"], row["phrase_pl"])
        assert phrases.setdefault(item, labels) == labels
        panels[model][item, wording] = responses
    items = sorted(human)
    human_shift = {item: values[1] - values[0] for item, values in human.items()}
    total = {"human_zero_shift_error_pp": mean(map(abs, human_shift.values())), "models": {}}
    reductions = {}
    for model, panel in panels.items():
        matched = {}
        shifts = {}
        for wording in "ab":
            paired_shifts = {item: panel[item, wording][1] - panel[item, wording][0] for item in items}
            shifts[wording] = paired_shifts
            gap = mean(map(abs, paired_shifts.values()))
            shift_errors = [shift - human_shift[item] for item, shift in paired_shifts.items()]
            shift_mae = mean(map(abs, shift_errors))
            matched[wording] = {
                "absolute_gap_pp": gap,
                "mean_signed_shift_pp": mean(paired_shifts.values()),
                "mean_signed_shift_error_pp": mean(shift_errors),
                "signed_shift_error_pp": shift_mae,
                "per_language_mae_pp": {
                    lang: mean(abs(panel[item, wording][i] - human[item][i]) for item in items)
                    for i, lang in enumerate(("en", "pl"))
                },
                "gap_within_threshold": {threshold: gap <= threshold
                                         for threshold in SENSITIVITY_THRESHOLDS_PP},
                "shift_mae_within_threshold": {threshold: shift_mae <= threshold
                                               for threshold in SENSITIVITY_THRESHOLDS_PP},
                "item_abs_shift_at_least_threshold": {
                    threshold: sum(abs(shift) >= threshold for shift in paired_shifts.values())
                    for threshold in SENSITIVITY_THRESHOLDS_PP
                },
                "rank_agreement_with_human": {
                    lang: correlation(ranks([panel[item, wording][i] for item in items]),
                                      ranks([human[item][i] for item in items]))
                    for i, lang in enumerate(("en", "pl"))
                },
            }
        reductions[model] = matched["a"]["absolute_gap_pp"] - matched["b"]["absolute_gap_pp"]
        deltas = [abs(shifts["a"][item]) - abs(shifts["b"][item]) for item in items]
        qualifying = []
        for item in items:
            a, b = shifts["a"][item], shifts["b"][item]
            if min(abs(a), abs(b)) >= 10 and a * b > 0:
                en, pl = phrases[item]
                qualifying.append({"item": item, "en": en, "pl": pl, "a_pp": a, "b_pp": b,
                                   "published_human_pp": human_shift[item]})
        total["models"][model] = {
            "matched_wordings": matched,
            "reduction_pp": reductions[model],
            "reduction_item_bootstrap_95pct_pp": item_bootstrap_95pct(deltas),
            "large_consistent_pairs": qualifying,
            "gap_only_polish_changed_pp": mean(abs(panel[item, "b"][1] - panel[item, "a"][0]) for item in items),
            "gap_only_english_changed_pp": mean(abs(panel[item, "a"][1] - panel[item, "b"][0]) for item in items),
        }
    total["leave_one_configuration_out_pp"] = {
        excluded: mean(value for model, value in reductions.items() if model != excluded) for excluded in reductions
    }
    total["share_of_pooled_reduction_qwen_gemma"] = (reductions["qwen"] + reductions["gemma"]) / sum(reductions.values())
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("telemetry", type=Path, nargs="?", default=HERE / "model-responses.csv")
    parser.add_argument("--export", action="store_true", help="Rebuild raw telemetry from local run records")
    parser.add_argument("--pairs", type=Path, help="Also verify secondary outcomes from the paired table")
    args = parser.parse_args()
    if args.export:
        generate_telemetry(STUDY, args.telemetry)
    result = calculate(args.telemetry)
    if args.pairs:
        result["secondary"] = secondary(args.telemetry, args.pairs)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
