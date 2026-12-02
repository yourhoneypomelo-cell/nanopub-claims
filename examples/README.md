# Synthetic examples

The original `case.example.json` and `draft.example.json` illustrate a small input and its draft.
The files `case.atomic-20.example.json` and `draft.atomic-20.example.json` contain a fabricated
engineering passage and 20 worked example assertions. The examples cover quantities, conditions,
comparisons, attribution and uncertainty. They are practice material.

Copy a case file to `case.json` in an empty input directory, then run these commands with your paths.

```bash
python3 scripts/np.py prepare --input example-input --work example-work --output example-output
python3 scripts/np.py add examples/draft.atomic-20.example.json --work example-work --output example-output
python3 scripts/np.py finalize --work example-work --output example-output
```

Check `example-output/result.json` for the case ID, claim status and evidence locations. Inspect
`report.md` or the TriG export to compare the machine and reader views of the same assertions.
