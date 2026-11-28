# Polish–English probability judgments

Reproduction code and study settings for a comparison of two prompt wordings across 29 Polish–English probability-expression pairs and five language model configurations.

## Reproduce the filed estimate

Extract the results archive. Put its `model-responses.csv` and `paired-results.csv` in the working directory, then run:

```sh
python3 reproduce.py model-responses.csv --pairs paired-results.csv
```

The script verifies the 580 timestamped responses, reconstructs the analyses specified in `protocol.md`, and reports the model-level and pooled paired item-bootstrap intervals for the exploratory wording contrast. It uses the Python standard library and requires no provider access. The observed pooled reduction is 7.39 percentage points, with an item-bootstrap interval of 3.98–10.90. The interval crosses the exploratory five-point threshold.

The [Zenodo archive](https://doi.org/10.5281/zenodo.24638161) holds the original CSV and paired table. The accompanying `model-responses-desk.csv` contains the same observations and UTC instants with UTC timestamps ending in `Z` and one line per call. Trailing line breaks in the raw reply field were removed from this copy. The same command accepts either CSV.

The exact user prompts and request order are in `prompts/`. The serving settings are in `serving/`. The reconstructed human benchmark can be checked with:

```sh
python3 human-verification/verify_human.py connected.xlsx pretest.csv stimuli.csv
```

Download the human source workbook and CSV from the [authors’ OSF archive](https://doi.org/10.17605/OSF.IO/YDVXJ), file IDs `wjh9f` and `keq53`. Compare their SHA-256 values against `frozen-design.json`. See [the source article](https://doi.org/10.1017/jdm.2025.3) for the original bilingual survey.

The Python code is MIT licensed. See [data and attribution](DATA-LICENSE.md) for the accompanying materials.
