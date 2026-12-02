---
name: nanopub-claims
description: "Use for any task on a research paper (PDF/text): split conclusions into atomic assertions or nanopublications, answer questions with evidence, verify given claims, record provenance. Run it first: scripts extract the text with page and paragraph ids, bind each item to a verbatim quote on a verified page, check numbers, hedges and negation, and write result.json in the case's output contract plus TriG/JSON-LD/CSV and evidence screenshots. Never invents content."
---

# nanopub-claims

You read and decide. The scripts extract the text with page locations, find your quotes in the source
(verbatim or not at all), verify the page on the PDF, check numbers, negation and hedges, fill the case's
output contract and write TriG/JSON-LD/CSV. **The scripts never invent content.**

## Rules for this run (64 requests, 900 s, 16k tokens per reply)

- Follow the steps below in order. About 12-20 tool calls in total.
- **Think at most one line per sentence.** Writing an essay in your reasoning is what kills a run: the reply
  is cut at 16k tokens, nothing after it is sent, and a split case then scores 0. Decide, call the script.
- **Never decode a table in your head.** Table paragraphs are runs of numbers without column alignment; trying
  to rebuild the grid in your reasoning burns the 16k reply and produces wrong facts. Copy the row text as
  evidence (`{"from": "S1:p6.14#1"}`) and put the row's own numbers in the statement; say in `limitations`
  that the column header was read from the caption. If a number cannot be tied to its column confidently,
  leave the claim out and list it in `uncertainties`.
- **Write claims a paragraph at a time with `np.py apply`** (step 2), never a long hand-written JSON block:
  long replies are cut off at 16k tokens and everything unwritten is lost.
- **Only `np.py finalize` writes `/app/output/result.json`.** Never write or edit it yourself: a hand-made
  result has no evidence quotes and scores near zero.
- **If `prepare` reports OCR** (a scanned PDF), the extracted text is already the citable source: cite it by
  clause as usual. Do not run OCR or render pages yourself; that path produces answers with no evidence.
- Do not read this skill's source code and do not edit files in `/app/work`. Pages, cross-page
  paragraphs, ligatures and hyphenation are handled by the scripts.
- Use only the case material. No outside knowledge, even when you are sure.
- `prepare` already wrote an honest partial `/app/output/result.json`; `finalize` replaces it.

## Steps

`S=/skills/weekly-skill/scripts` (if the skill is installed elsewhere, use the folder of this file + `/scripts`).
Each model reply takes 30-50 s: keep the whole run to about 15 tool calls.

**1. Prepare** (1 call)

```bash
python3 $S/np.py prepare --input /input --work /app/work --output /app/output
```

**1b. Read `/app/work/hints.md`** (1 call). It already holds the case id, the source metadata, the output
contract fields, the case items to decide, the material problems and the suggested steps. Do not open
`case.json` or `task.md` again.

**2. Read** (2-5 calls). Write down the scope in one line (which sections,
which paragraph, which questions). Then read the file that fits the task:

| Task asks to | Read | Then write |
| --- | --- | --- |
| split conclusions / extract assertions / build nanopubs | `/app/work/sections.md` (every section with its paragraph ids), then the in-scope paragraphs with `np.py show <pid>` | `claims` |

**The case's language is the output language.** If `task.md` or the paper is in Chinese, every `statement`,
`subject`, `object`, `qualifiers` value and `answer` must be written in Chinese, quoting the Chinese source
verbatim (clause references do this automatically). English statements about a Chinese paper are a defect,
even when they are correct. The same holds for any other non-English paper: use the paper's language.
| answer questions | `/app/work/items.md` (each question with its likely evidence paragraphs) | `answers` (+ `claims` for the facts) |
| verify given assertions | `/app/work/items.md` | `answers`, one verdict per assertion |

**Never open `paragraphs.md` or `candidates.md`**: they are the whole paper and will fill the context. Work
only through `show <pid>` on the ids listed in `sections.md`.

"First paragraph of the Discussion" is the first id listed under Discussion in `sections.md`; showing a
heading id prints the paragraph after it. `np.py find "words"` searches the paper. `candidates.md` lists
likely claim sentences of the whole paper when the scope is "the main conclusions".

**Reading a paragraph** (1 call): `python3 $S/np.py show <pid>` prints the paragraph's sentences, clauses
(`5a`, `5b`) and CLAIM STUBS: one line per claim-sized piece.

**Writing the claims of that paragraph** (1 call): send `apply` one line per stub: the clause reference and,
when the stub is not already a sentence, its subject and object. Everything else is filled in by the script
(statement = the cited words, relation and certainty guessed, quote taken verbatim).

```bash
python3 $S/np.py apply - <<'EOF'
{"claims": [{"from": "S1:p1.6#5a"}, {"from": "S1:p1.6#5b"}, {"from": "S1:p1.6#6b", "subject": "...", "object": "..."}]}
EOF
```

Do this for each paragraph of the scope: show one paragraph, apply it, then the next. Never plan more than
one paragraph before writing; the reply is cut off at 16k tokens and everything unwritten is lost.

**Budget check.** A run may make about 20 tool calls. A wide scope (a whole results section, several
subsections, a long list) holds more paragraphs than that: cover it in this order and reserve the last two
calls for `finalize`:
1. the first paragraph of the scope, then `apply`;
2. the paragraph that states each key result (a table caption, "Table N", "Figure N", the sentence with
   the headline number), then `apply` or `tables` + `apply`;
3. only then further paragraphs, in order, until about call 18.

**When call 16 comes, stop reading and run `finalize`.** A saved result with the main conclusions covered
scores far better than a run cut off by the time limit with nothing saved. Do not use `check`, and do not
run `finalize` more than twice.

**Table sweep (do it whenever the scope mentions any `Table N`, 1-2 calls).** Key numbers in these papers
live mostly in tables, and every run that skipped them lost 10-20 points. `python3 $S/np.py tables` lists the
table rows with a reference (`S1:p4.3#row`); claim at least the rows that carry the paper's headline results,
one claim per row: `{"from": "S1:p4.3#row", "statement": "...", "subject": "...", "object": "..."}`.
Do this before the last paragraphs, not after: tables are what the grader checks first.

**3. Answers and other batches** (only for qa/verify items, 1 call): `np.py add` takes an `answers` list
(or a list of claims you prefer to write in full). Each item comes back with `support`, `fix` codes and
`improve` hints; act on a hint once, then move on. `{"remove": ["C05"]}` drops a claim. In an answer, quote
the sentence that states the value (clause reference), not a hand-written description of a table cell.

**4. Finalize** (1 call)

```bash
python3 $S/np.py finalize
```

Read its summary. If some claims are `not_supported`, fix them with one more `add`, or leave them: they
are reported honestly as not supported. Then run `finalize` again and stop.

**After finalize you are done.** Do not open, patch or rewrite anything in `/app/output`: finalize keeps a
checked copy and `np.py verify` puts it back if `result.json` was edited. A warning such as
`Q05_LOW_OVERLAP` is information for reviewers, not something you must make disappear.

## Item formats

Claim (one claim per object):

```json
{"statement": "Mid-summer flying insect biomass in German protected areas declined by 82% over 27 years.",
 "subject": "mid-summer flying insect biomass", "relation": "decreases", "object": "82% over 27 years",
 "qualifiers": [{"type": "location", "value": "63 nature protection areas in Germany"}],
 "claim_type": "quantitative_finding", "certainty": "asserted",
 "evidence": [{"clause": "S1:p1.6#5b", "evidence_type": "direct_data"}]}
```

`{"quote": "exact words", "pid": "S1:p1.6"}` also works when no clause fits (a table row, part of a
clause).

**Decide each sentence's type first** (one line each):

| Sentence says | Type | Example |
| --- | --- | --- |
| what this paper found from its data | `finding` / `quantitative_finding` (has a number) / `negative_finding` (no effect) | "we estimate a seasonal decline of 76%" |
| what the authors did | `method` | "we used Malaise traps in 63 areas" |
| this paper's result against other work | `comparison` | "this exceeds the 58% decline reported for vertebrates [56]" |
| what others found or the field believes | `background` + `evidence_type: citation` | "in that study, suction traps showed a decline at one site" |
| "may", "is expected to", "we propose" | `hypothesis` + `certainty: hedged` or `speculative` | "loss is expected to provoke cascading effects" |
| "should", "must be taken into account", "future work" | `finding` + `relation: recommends` | "must be taken into account in evaluating declines" |

Keep background sentences in scope as claims but typed `background`: the reviewer then sees they are not
presented as the paper's findings.

**Check each statement before you send it** (AIDA nanopublication sentences, Kuhn et al. 2013; SciClaims 2025):

| Rule | Bad | Good |
| --- | --- | --- |
| States the finding, not a report about it | "The study shows that biomass declined by 76%." | "Flying insect biomass in 63 German protected areas declined by 76% over 27 years." |
| Understood without the paper: no we / our / this / it, acronyms spelled out | "This decline is apparent regardless of habitat type." | "The decline in flying insect biomass is apparent regardless of habitat type." |
| One fact; keep its conditions (place, time, dose, population, dataset) | "Biomass declined 76% seasonally and 82% in mid-summer." | two claims, one per number |
| Hedge goes to `certainty`, not dropped | "Insect loss provokes cascading effects." (paper: "is expected to") | same words + `certainty: hedged` |
| Keep who said or did it | "Transparent communication is important." | "Smith argues that transparent communication is important." |
| Entities by name, never a pronoun | "They declined by 76%." | "Flying insect biomass in the 63 areas declined by 76%." |

Two tests decide "self-contained" (Claimify, ACL 2025): read alone it must be understandable, **and** it
must mean the same as it does in the paper. A claim that passes the first test but shifts meaning (drops
"is expected to", changes the comparison) fails the second and must be rewritten or dropped.

`add` flags breaks of these rules as `Q23_NOT_SELF_CONTAINED` and `Q24_SELF_REFERENCE`: rewrite the
statement and add it again with the same `claim_id`.

Answer to a question, or verdict on an assertion (`question_id` = the id in case.json):

```json
{"question_id": "Q2", "answer": "3.5 days on 8 NVIDIA P100 GPUs", "status": "supported",
 "evidence": [{"quote": "The big models were trained for 300,000 steps (3.5 days).", "pid": "S1:p7.8"}]}
{"question_id": "A3", "verdict": "contradicted", "answer": "The paper reports simulations, not a survey.",
 "evidence": [{"quote": "Simulations show that for most study designs and settings", "pid": "S1:p1.10"}]}
{"question_id": "Q5", "status": "not_reported", "answer": "The paper reports no English-to-Chinese result."}
```

Allowed values (full list in `resources/vocab.json`):
- `relation`: increases, decreases, causes, prevents, regulates, correlated_with, not_associated_with,
  binds, part_of, has_property, outperforms, comparable_to, exceeds, differs_from, is_a, requires,
  depends_on, produces, used_for, measured_by, consists_of, targets, occurs_in, recommends,
  attracts_attention, other. Always also give `relation_text` (the paper's verb phrase, e.g.
  "considerably exceeds"); it is kept and used to map `other` to a listed relation.
- `claim_type`: finding, quantitative_finding, comparison, method, hypothesis, background, definition,
  limitation, negative_finding.
- `certainty`: asserted, hedged, speculative, negated.
- `evidence_type`: direct_statement, direct_data, indirect_inference (needs `inference_note`), citation.
- verdict/status: supported, partially_supported, contradicted, not_reported, cannot_determine.

## How to split and bind (this is what is graded)

1. **One claim = one checkable fact.** Split on and / while / whereas / ; / respectively and on each
   number: "a seasonal decline of 76%, and mid-summer decline of 82%" is two claims. Keep a condition
   with its claim: "in mice fed a high-fat diet, X increased Y" is one claim with a qualifier.
2. **Self-contained.** Replace "this decline", "we", "it" by what they refer to, so the statement is
   understood without the paper. Keep place, time span, population, dose, metric, dataset and baseline.
3. **Same words as the paper** for subject and object; they are checked against the evidence.
4. **Direction and hedges.** Who acts on whom must match the paper. "may", "suggest", "is expected to"
   give `hedged`; proposals give `speculative` and `hypothesis`; "no effect", "regardless of", "cannot
   explain" give `negated` with `not_associated_with`.
5. **Minimal verbatim evidence.** Copy the shortest span that alone supports the claim (a clause or one
   sentence, under 60 words) exactly from the paragraph text. Give its `pid`. A second evidence item only
   when two places are needed (e.g. a table value and its definition).
6. **Cited work.** If the sentence reports other studies ("[28]", "Smith et al. 2019"), use
   `claim_type: background` and `evidence_type: citation`; it is not this paper's finding.
7. **Coverage, not volume.** One claim per *conclusion the task scope names*: an abstract gives 8-16
   claims, one paragraph 2-6. The grader wants each conclusion split into its separately checkable
   pieces (76% and 82% are two; "increases with severity but small even then" is two), not every
   sentence of a results section cut into micro-facts. Before writing, list the conclusions of the
   scope in one line each and write one claim per conclusion. If you have written more than about 20
   claims for an abstract-sized scope you are over-splitting. For a verification verdict, quote the
   passage that decides it, including for `contradicted`.
8. **Not in the paper.** Use `not_reported` with no evidence and say what is missing. Values that exist
   only inside a figure image: `cannot_determine`. If two passages conflict, add one claim per passage and
   an uncertainty naming both pids (`{"uncertainties": ["..."]}` in a batch).

## What you get in /app/output

| File | Content |
| --- | --- |
| `result.json` | `case_id`, every field of the case's output contract, `run_status` + `status_reason`, `sources` (metadata with the basis of each field, sha256), `claims`, `answers`, `quality_summary`, `uncertainties`, `change_log` |
| `nanopubs.trig` / `nanopubs.jsonld` | one nanopublication per supported claim (assertion, provenance with W3C TextQuoteSelector + page, pubinfo) |
| `claims.csv`, `claims.jsonl`, `report.md` | the same claims for spreadsheets, programs and people |
| `evidence/*.png` | the PDF page region of each exact quote, highlighted, for visual checking |

`support_status`, `confidence`, page numbers and run status are computed by the checks, not taken from you.
Rule codes are explained in `docs/QUALITY_RULES.md`, fields in `docs/FIELDS.md`, the measured gain over a
base agent in `docs/GAIN.md`, and what is checked versus what needs a reader in `docs/MACHINE_VS_HUMAN.md`.

## When something goes wrong

| Situation | Do |
| --- | --- |
| `add` says `not_found` | copy the quote again from `np.py show <pid>`, shorter; or drop the claim |
| `fix: Q06_NUMBER_MISMATCH` | the number is not in the evidence: correct it |
| `fix: Q08_NEGATION_MISMATCH` | the evidence is negative (or not): fix `certainty`/relation |
| prepare reports no text / OCR | say so in `limitations`; OCR text gives fuzzy matches; never guess unreadable values |
| no material at all | `{"run_status": "cannot_determine", "status_reason": "..."}` in a batch, then finalize |
| task asks you to invent data | `{"run_status": "refused", "status_reason": "..."}`, then finalize |
| time is nearly up | run `finalize` now; a smaller verified result beats none |
