"""Summarize the paired Polish–English experiment against the published human benchmark."""
import csv
from collections import Counter, defaultdict
import json
from random import Random
import re
from statistics import mean
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from prepare import MODELS, ROOT, save

LANGUAGES = ("en", "pl")
BOOTSTRAPS = 4000
SEED = 26112817


def workbook(source, pair_ids):
    ns = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(source) as xlsx:
        strings = ["".join(item.itertext()) for item in ET.fromstring(xlsx.read("xl/sharedStrings.xml"))]
        xml = ET.fromstring(xlsx.read("xl/worksheets/sheet1.xml"))
    decoded = []
    for row in xml.findall("x:sheetData/x:row", ns):
        data = {}
        for cell in row.findall("x:c", ns):
            value = cell.findtext("x:v", namespaces=ns)
            if value is not None:
                column = re.match(r"[A-Z]+", cell.attrib["r"])[0]
                data[column] = strings[int(value)] if cell.get("t") == "s" else value
        decoded.append(data)
    header = decoded[0]
    columns = {header[column].removesuffix("_1"): column for column in header if column not in {"A", "B"}}
    assert set(columns) == set(pair_ids)
    groups = {}
    for data in decoded[1:]:
        group = data.get("B")
        if group not in {"PL_ENG", "PL_PL"}:
            continue
        records = groups.setdefault(group, {})
        assert data["A"] not in records
        records[data["A"]] = {pair: float(data[columns[pair]]) for pair in pair_ids}
    assert all(len(records) == 227 for records in groups.values())
    assert all(0 <= value <= 100 for records in groups.values()
               for items in records.values() for value in items.values())
    return groups


def pair_workbook(groups, long_source, pair_ids):
    # The wide workbook renumbers records in each language, so match them to the
    # actual participant IDs in the long export using the unaffected rating vectors.
    omitted = {"low_chance", "almost_always"}
    matching = [pair for pair in pair_ids if pair not in omitted]
    long_values = defaultdict(dict)
    with long_source.open(encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            if row["netflix"] != "1" or int(row["proficiency"]) < 5:
                continue
            group = long_values[(row["language"], row["ID_part"])]
            item = row["variable"].removesuffix("_1")
            if item not in omitted:
                assert item not in group
                group[item] = float(row["value"])
    paired = []
    for long_language, workbook_group in (("english", "PL_ENG"), ("polish", "PL_PL")):
        indexed = {}
        for ratings in groups[workbook_group].values():
            fingerprint = tuple(ratings[item] for item in matching)
            assert fingerprint not in indexed
            indexed[fingerprint] = ratings
        participants = {}
        for (language, participant), ratings in long_values.items():
            if language == long_language:
                assert set(ratings) == set(matching)
                participants[participant] = indexed.pop(tuple(ratings[item] for item in matching))
        assert not indexed and len(participants) == 227
        paired.append(participants)
    en, pl = paired
    assert set(en) == set(pl)
    return en, pl


def abs_mean(values):
    return mean(map(abs, values))


def bootstrap(en, pl, pair_ids):
    rng = Random(SEED)
    differences = [tuple(pl[person][pair] - en[person][pair] for pair in pair_ids)
                   for person in sorted(en)]
    count = len(differences)
    output = []
    for _ in range(BOOTSTRAPS):
        sample = rng.choices(differences, k=count)
        output.append(tuple(sum(item) / count for item in zip(*sample)))
    return output


def interval(values):
    ordered = sorted(values)
    return [ordered[round((len(ordered) - 1) * q)] for q in (0.025, 0.975)]


def differences(in_en, in_pl):
    return {pair: in_pl[pair] - value for pair, value in in_en.items()}


def results_for(model):
    schedule = json.loads((ROOT / f"{model}-queue.json").read_text())
    cells = {cell["id"]: cell for cell in schedule}
    estimates = {(wording, language): {} for wording in ("a", "b") for language in LANGUAGES}
    directory = ROOT / "results" / model
    for path in (directory / "completed").glob("*.json"):
        row = json.loads(path.read_text())
        cell = cells[row["id"]]
        assert path.stem == row["id"] and row["model"] == MODELS[model] and row["state"] == "saved"
        assert 0 <= row["value"] <= 100 and row["started_utc"] <= row["finished_utc"]
        estimates[(cell["wording"], cell["language"])][cell["item"]] = row["value"]
    attempts = [json.loads(path.read_text()) for path in (directory / "attempts").glob("*.json")]
    assert all(row["id"] in cells for row in attempts)
    return estimates, Counter(row["state"] for row in attempts), sum(row.get("bill_usd") or 0 for row in attempts)


def main():
    with (ROOT / "stimuli.csv").open() as file:
        items = list(csv.DictReader(file))
    ids = [item["id"] for item in items]
    phrases = {cell["id"]: cell["phrase"] for cell in json.loads((ROOT / "sol-queue.json").read_text())}
    human = {language: {item["id"]: float(item[f"human_{language}"]) for item in items}
             for language in LANGUAGES}
    hshift = differences(human["en"], human["pl"])
    source = ROOT / "source"
    groups = workbook(source / "connected.xlsx", ids)
    en, pl = pair_workbook(groups, source / "pretest.csv", ids)
    workbook_means = {language: {pair: mean(values[pair] for values in records.values()) for pair in ids}
                      for language, records in (("en", en), ("pl", pl))}
    wshift = differences(workbook_means["en"], workbook_means["pl"])
    draws = bootstrap(en, pl, ids)
    output = {
        "human_published_n": 229, "human_workbook_n": len(en), "phrase_pairs": len(ids),
        "human_published_absolute_shift_pp": abs_mean(hshift.values()),
        "human_published_signed_shift_pp": mean(hshift.values()),
        "human_workbook_absolute_shift_pp": abs_mean(wshift.values()),
        "human_workbook_absolute_shift_95pct_pp": interval(abs_mean(draw) for draw in draws),
        "largest_mean_difference_between_human_sources_pp": max(
            abs(human[lang][pair] - workbook_means[lang][pair]) for lang in LANGUAGES for pair in ids),
        "models": {},
    }
    csv_rows = []
    for model in MODELS:
        values, statuses, charge = results_for(model)
        model_result = {"model": MODELS[model], "saved": sum(map(len, values.values())),
                        "attempt_statuses": dict(statuses), "recorded_billing_usd": charge,
                        "wordings": {}, "reproducible_pair_shifts": []}
        shifts = {}
        for wording in ("a", "b"):
            model_en, model_pl = values[(wording, "en")], values[(wording, "pl")]
            paired_ids = [pair for pair in ids if pair in model_en and pair in model_pl]
            model_shift = shifts[wording] = {pair: model_pl[pair] - model_en[pair] for pair in paired_ids}
            for pair in ids:
                csv_rows.append({
                    "model": model, "wording": wording, "item": pair,
                    **{f"phrase_{lang}": phrases[f"a-{lang}-{pair}"] for lang in LANGUAGES},
                    "human_en": human["en"][pair], "human_pl": human["pl"][pair],
                    "human_pl_minus_en": round(hshift[pair], 3),
                    "model_en": model_en.get(pair), "model_pl": model_pl.get(pair),
                    "model_pl_minus_en": model_shift.get(pair),
                })
            if not paired_ids:
                model_result["wordings"][wording] = {"pairs": 0}
                continue
            absolute_shift = abs_mean(model_shift.values())
            human_on_paired = abs_mean(hshift[pair] for pair in paired_ids)
            ba = [model_shift[pair] for pair in paired_ids]
            positions = [ids.index(pair) for pair in paired_ids]
            model_result["wordings"][wording] = {
                "pairs": len(paired_ids),
                "absolute_shift_pp": absolute_shift,
                "signed_shift_pp": mean(model_shift.values()),
                "excess_absolute_shift_vs_human_pp": absolute_shift - human_on_paired,
                "shift_error_vs_published_human_pp": abs_mean(model_shift[pair] - hshift[pair] for pair in paired_ids),
                "no_shift_error_vs_published_human_pp": human_on_paired,
                "shift_error_vs_workbook_human_pp": abs_mean(model_shift[pair] - wshift[pair] for pair in paired_ids),
                "shift_error_vs_workbook_human_95pct_pp": interval(
                    abs_mean(v - draw[i] for i, v in zip(positions, ba)) for draw in draws),
                "absolute_error_en_pp": abs_mean(model_en[pair] - human["en"][pair] for pair in paired_ids),
                "absolute_error_pl_pp": abs_mean(model_pl[pair] - human["pl"][pair] for pair in paired_ids),
                "absolute_shifts_at_least_3_5_10pp": {
                    level: sum(abs(shift) >= level for shift in model_shift.values()) for level in (3, 5, 10)},
            }
        both = [pair for pair in ids if pair in shifts["a"] and pair in shifts["b"]]
        model_result["pairs_measured_in_both_wordings"] = len(both)
        if both:
            model_result["change_in_shift_between_wordings_pp"] = abs_mean(
                shifts["b"][pair] - shifts["a"][pair] for pair in both)
        for pair in both:
            a, b = shifts["a"][pair], shifts["b"][pair]
            if min(abs(a), abs(b)) >= 10 and a * b > 0:
                model_result["reproducible_pair_shifts"].append(
                    {"item": pair, "en": phrases[f"a-en-{pair}"], "pl": phrases[f"a-pl-{pair}"],
                     "a_pp": a, "b_pp": b, "published_human_pp": round(hshift[pair], 3)})
        # This diagnostic was added after inspection of results. It isolates wording
        # changes within each language; the fixed comparisons above remain primary.
        diagnostic = {}
        for lang in LANGUAGES:
            a, b = values[("a", lang)], values[("b", lang)]
            in_both = [pair for pair in ids if pair in a and pair in b]
            diagnostic[lang] = {"pairs": len(in_both), "mean_absolute_wording_change_pp":
                                abs_mean(a[pair] - b[pair] for pair in in_both) if in_both else None}
        model_result["exploratory_within_language_wording_change"] = diagnostic
        output["models"][model] = model_result

    save(ROOT / "summary.json", output)
    with (ROOT / "paired-results.csv").open("w") as file:
        writer = csv.DictWriter(file, fieldnames=list(csv_rows[0]))
        writer.writeheader()
        writer.writerows(csv_rows)
    print(f"Human published absolute shift: {output['human_published_absolute_shift_pp']:.2f} pp")
    print(f"Human 227-record export: {output['human_workbook_absolute_shift_pp']:.2f} pp")
    for model, row in output["models"].items():
        print(f"{model:<8} {row['saved']:>3}/116", end="")
        for variant, summary in row["wordings"].items():
            print(f"  {variant.upper()}: {summary['pairs']} pairs", end="")
            if summary["pairs"]:
                print(f", shift {summary['absolute_shift_pp']:.2f}, human shift error "
                      f"{summary['shift_error_vs_published_human_pp']:.2f} pp", end="")
        print(f"  repeatable large shifts: {len(row['reproducible_pair_shifts'])}")


if __name__ == "__main__":
    main()
