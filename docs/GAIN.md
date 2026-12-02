# Measured local benefit

The local evaluation compares each model with and without the Skill on the same inputs using
DeepSeek Harness, a 900-second limit, a 64-dispatch limit, and a 16,384-token response cap.
A dispatch journal includes retries. The local rubric measures case completion, factual coverage,
source evidence, location, metadata and treatment of uncertainty. Organizer scores require the
organizer's fixed cases and judging environment.

## Paired results

The first hard-budget candidate has nine recorded pairs on three development cases. The table
uses scorer r25 and the saved case inputs. Earlier versions accepted some incorrect assignments of
values to study groups and missed correct claims split across rows. The stage fingerprint of this
historical candidate is `b533b30a1e6da00c8780ad1bfccad016c55f3413a2bf90ed05ed9f3c7e60202e`.
Partial answers with model budget or time cutoffs remain in the measurements.

| Model ID | Cases | Base score | Skill score | Base seconds | Skill seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| qwen3.8-27b | 3 | 56.27 | 75.00 | 329.63 | 524.73 |
| cn:hy4flash-free | 3 | 37.93 | 97.07 | 219.87 | 413.97 |
| cn:deepseek-v4.1-flash | 3 | 95.93 | 94.87 | 398.17 | 426.63 |

The wide assertion-splitting case exposed a regression in the high tier (97.3 to 84.6).
The low-tier Skill timed out with no extracted claims, and the middle-tier Skill hit the
request cap with a retained partial artifact. Both the low and middle baselines exhausted
their model-token budgets on that case. On the question-answering and verification cases,
all three Skill runs scored 100 by this local rubric.

## Evidence from later fixes

A later cross-page evidence repair kept the physical PDF pages of continued text. Replaying a
real research article restored the correct page and coordinates for an originally misattributed
quote. A separate native verification run with the revised Skill scored 100 in 174.9 seconds,
against 92.5 in 119.9 seconds for the matching same-model baseline. This compares one case,
one model and the matching budget.

Earlier measurements were revised after the scorer learned to read baseline field layouts
and verified alternative source pages. The positive gains have concentrated in source
location and structure. Wide-scope coverage and time to first saved claim remain important
sources of variation.
