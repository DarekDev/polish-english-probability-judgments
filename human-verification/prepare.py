"""Build and freeze the stimulus queue from the archived survey and Supplement A."""
import csv
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
from random import Random
import re

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "source"
MODELS = {
    "sonnet": "claude-sonnet-5-5",
    "sol": "gpt-6.2-sol",
    "hydrogen": "gemini-4-hydrogen-low",
    "qwen": "qwen/qwen3.6-35b-a3b",
    "gemma": "google/gemma-4-31b-it",
}
ANSWERS = {
    "en": "Respond with one number from 0 to 100 inclusive. Return only the number.",
    "pl": "Odpowiedz jedną liczbą od 0 do 100 włącznie. Podaj tylko liczbę.",
}
REWORD = {
    "en": "What probability, expressed as a percentage, does this expression convey?",
    "pl": "Jakie prawdopodobieństwo, wyrażone w procentach, oznacza to wyrażenie?",
}
SEED = 261128


def save(path, value):
    payload = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(path)


def freeze(path, value):
    if path.exists():
        if json.loads(path.read_text()) != value:
            raise ValueError(f"Frozen file changed: {path.name}")
    else:
        save(path, value)


def main():
    qsf = json.loads((SOURCE / "survey.qsf").read_text())
    questions = {row["Payload"]["QuestionID"]: row["Payload"] for row in qsf["SurveyElements"]
                 if row["Element"] == "SQ"}
    with (ROOT / "stimuli.csv").open() as file:
        pairs = list(csv.DictReader(file))
    assert len(pairs) == len({pair["id"] for pair in pairs}) == 29
    cells = []
    for pair in pairs:
        for lang in ("en", "pl"):
            raw = questions[pair[f"{lang}_qid"]]["QuestionText"]
            parts = [unescape(part.strip()) for part in re.findall(r"<center>([^<]*)</center>", raw)]
            header, phrase = parts
            assert header == {
                "en": "Assess the probability in %:", "pl": "Oceń prawdopodobieństwo frazy w %:",
            }[lang]
            for wording, question in (("a", header), ("b", REWORD[lang])):
                cells.append({
                    "id": f"{wording}-{lang}-{pair['id']}", "item": pair["id"], "language": lang,
                    "wording": wording, "phrase": phrase,
                    "prompt": f"{question}\n\n{phrase}\n\n{ANSWERS[lang]}",
                })
    assert len(cells) == len({cell["id"] for cell in cells}) == 116
    for offset, model in enumerate(MODELS):
        schedule = cells.copy()
        Random(SEED + offset).shuffle(schedule)
        freeze(ROOT / f"{model}-queue.json", schedule)
    frozen_inputs = ("source/survey.qsf", "source/supplement.pdf", "source/connected.xlsx", "source/pretest.csv",
                     "stimuli.csv", "protocol.md", "prepare.py")
    freeze(ROOT / "frozen-design.json", {
        "source": "https://osf.io/ydvxj/",
        "input_hashes": {file: sha256((ROOT / file).read_bytes()).hexdigest() for file in frozen_inputs},
        "models": MODELS, "queue_seeds": {model: SEED + i for i, model in enumerate(MODELS)},
        "queue_hashes": {model: sha256((ROOT / f"{model}-queue.json").read_bytes()).hexdigest()
                         for model in MODELS},
    })
    print(f"Frozen {len(cells)} cells per model, {len(cells) * len(MODELS)} total.")


if __name__ == "__main__":
    main()
