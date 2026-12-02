# Gain over a base agent, measured

Same model (Qwen3.8-27B), same case, same budget (900 s, 16k tokens per reply), same runtime
(DeepSeekRuntime headless). The base run gets the identical task text without the skill.

| case | with skill | base agent | gain | what the base agent missed |
| --- | --- | --- | --- | --- |
| G2-01 LIGO letter | 100.0 | 54.5 | +45.5 | the abstract's headline numbers were never quoted |
| G1-06 GPT-4 report | 97.5 | 55.0 | +42.5 | table results skipped |
| G1-04 GAN | 95.6 | 53.9 | +41.7 | table results skipped |
| G1-01 ResNet | 35.0 | 0.0 | +35.0 | both hit the 16k cap; the skill had claims saved, the base had no output |
| S01 insects | 95.4 | 97.5 | -2.1 | prose-only paper: the base covers more, but is slower and its quotes are not verifiable |
| **mean of these five** | **84.7** | **52.2** | **+32.5** | |

Run records: `.tmp/bench/loop_skill_r2.jsonl`, `.tmp/bench/loop_base_r1.jsonl` in the development
workspace (not shipped). Scoring follows `ops/bench/score.py`: coverage of a hidden answer key, verbatim
evidence found in the PDF, page correctness, metadata, and honesty (a forbidden fact stated as supported
costs points).

## Where the gain comes from

1. **Table values.** The base agent writes prose conclusions and skips tables; the skill lists table rows
   with their header (`np.py tables`) and each claim copies a row verbatim, so the numbers are both found
   and checkable. Three of the four large gains are this.
2. **Verbatim evidence with a verified page.** The base agent's answers carry quotes that it rewrote; the
   skill rejects a quote that is not in the text and verifies the page on the PDF.
3. **Structure written for programs.** One nanopublication per claim (assertion, provenance with a W3C
   quote selector, pubinfo with the source DOI and file hash) plus JSON-LD and CSV; the base agent writes
   one JSON object of prose.
4. **Failure leaves less damage.** On G1-01 both sides hit the 16k cap; the skill had already saved claims,
   the base had nothing.

## Where the gain is not

- Answers whose every conclusion is in prose (S01): the base agent is competitive, and faster per useful
  answer. The skill trades some coverage for checkable evidence and exports.
- Time: the skill spends calls on locating and checking. Runs took 270-900 s; the base runs 150-400 s.
  The slow cases are wide scopes; the skill's budget rule (finalize by call 18) keeps the worst case
  bounded but does not make it fast.
