# Predicate vocabulary

Generated from `resources/vocab.json` (version 2.0.0). The draft writes the id; the TriG export uses the
IRI when an established ontology term exists, otherwise `https://w3id.org/nanopub-claims/predicate/<id>`.
Free relation phrases are mapped by the cue words (longest match wins) and kept as `relation_text`;
an unmapped phrase becomes `related_to` with a `W_PREDICATE_FREE` warning.

| id | label | use for | IRI | cues (EN / ZH) |
| --- | --- | --- | --- | --- |
| `has_value` | has measured value | a quantity, score, rate or statistic reported for the subject | sio:SIO_000216 | was, were, is, measured at, amounted to, value of, averaged, mean, median, totaled |
| `increases` | increases | the subject raises the object (level, rate, risk) | obo:RO_0002213 | increase, raise, elevat, enhance, boost, upregulat, promot, improv, 增加, 提高 |
| `decreases` | decreases | the subject lowers the object | obo:RO_0002212 | decrease, reduc, lower, declin, diminish, suppress, inhibit, downregulat, attenuat, 降低 |
| `causes` | causes | an explicit causal claim stated by the authors | obo:RO_0002410 | cause, lead to, led to, result in, resulted in, drive, induce, due to, attributable, 导致 |
| `prevents` | prevents | the subject protects against or blocks the object | obo:RO_0002599 | prevent, protect, block, abolish, 防止, 预防, 阻止 |
| `treats` | is effective for | an intervention is effective for a condition | obo:RO_0002606 | treat, efficacy, effective for, therapeutic, 治疗, 疗效 |
| `associated_with` | is associated with | a correlation or association without a causal claim | obo:RO_0002610 | associat, correlat, linked, related to, relation, co-occur, 相关, 关联, 有关 |
| `not_associated_with` | shows no association with | no significant effect, correlation or difference was found | — | no significant, not significant, not associated, no association, no effect, unrelated, no relation, did not differ, failed to, 无显著 |
| `predicts` | predicts | the subject is a statistical predictor of the object | — | predict, predictor, forecast, 预测 |
| `mediates` | mediates | the subject carries the effect of one variable on another | — | mediat, indirect effect, 中介 |
| `moderates` | moderates | the subject changes the strength or direction of an effect | — | moderat, interact, 调节 |
| `depends_on` | depends on | the subject varies as a function of the object or requires it | obo:RO_0002502 | depend, function of, require, rely, based on, contingent, 依赖, 取决于, 需要 |
| `outperforms` | performs better than | better on a stated metric than a comparator | — | outperform, better than, superior, beat, surpass, larger effect, 优于, 超过, 好于 |
| `underperforms` | performs worse than | worse on a stated metric than a comparator | — | underperform, worse than, inferior, smaller effect, 低于, 差于, 不如 |
| `comparable_to` | is comparable to | no meaningful difference from a comparator | — | comparable, similar to, on par, as well as, equivalent, matches, 相当, 相近, 持平 |
| `differs_from` | differs from | a stated difference without a better/worse judgement | sio:SIO_000317 | differ, difference, unlike, in contrast, distinct, 不同, 差异, 区别 |
| `exceeds` | exceeds | a value is above a threshold or criterion | — | exceed, above, greater than, more than, higher than, reach, meet, met, 超过, 高于 |
| `below` | falls below | a value is under a threshold or criterion | — | below, less than, lower than, under, fall short, does not meet, not meet, 未达到, 低于标准, 小于 |
| `part_of` | is part of | component, member or subset of | obo:BFO_0000050 | part of, component of, member of, subset of, include, 属于, 组成部分 |
| `consists_of` | consists of | composition of a sample, dataset or material | obo:BFO_0000051 | consist, compris, composed of, made up of, contain, dominated by, 由, 包含, 构成 |
| `is_a` | is a | classification or definition | rdfs:subClassOf | is a, is an, type of, kind of, defined as, classified as, 是一种, 定义为 |
| `located_in` | occurs in | place, population, time or condition where something occurs | obo:BFO_0000066 | occur, observed in, found in, located, present in, prevalent, 发生, 出现, 位于, 存在于 |
| `produces` | produces | the subject yields, synthesises or generates the object | obo:RO_0003000 | produce, yield, synthes, generat, form, emit, 生成, 产生, 合成 |
| `binds` | binds / interacts with | molecular binding or physical interaction | obo:RO_0002436 | bind, interact with, complex with, attach, 结合, 相互作用 |
| `used_for` | is used for | a method, tool or dataset is used for a purpose | sio:SIO_000233 | used for, used to, applied to, enable, allow, employ, 用于, 应用于 |
| `measured_by` | is measured by | the instrument, scale or method that measured something | — | measured by, measured with, assessed with, assessed by, quantified, estimated using, scale, questionnaire, 采用, 测量 |
| `achieves` | achieves | a system or method reaches a score or level | — | achiev, attain, obtain, score of, accuracy of, 取得, 获得 |
| `supports` | supports | evidence or result supports a hypothesis or conclusion | — | support, consistent with, confirm, corroborat, 支持, 证实, 一致 |
| `contradicts` | contradicts | evidence or result contradicts a hypothesis or prior finding | — | contradict, inconsistent with, refute, challenge, 矛盾, 不一致, 否定 |
| `recommends` | recommends | the authors recommend an action or future work | — | recommend, should, suggest that, call for, need to, 建议, 应当, 需要进一步 |
| `related_to` | is related to | fallback; relation_text states the actual relation | sio:SIO_000001 | — |

Closest established terms: `increases`/`decreases` use RO positively/negatively regulates, `treats`
uses RO 'is substance that treats', `associated_with` uses RO 'correlated with'. Terms without an
established equivalent (comparisons, thresholds, mediation) use the skill namespace so that downstream
users can map them once.

## Other controlled values

- evidence_type: `direct` (the quote states the assertion), `table` (the value is in a table row/cell; quote the row and, if needed, its header), `figure` (read from a figure or its caption), `calculation` (computed from quoted values; note shows the computation), `inference` (follows from the quote but is not stated in it; note explains), `background` (a cited work's finding reported by this paper), `method` (describes how the study was done)
- kind: `finding`, `comparison`, `interpretation`, `method`, `background`, `limitation`, `recommendation`, `definition`, `hypothesis`
- certainty: `definite`, `hedged`, `speculative`
- answer status: `answered`, `partially_answered`, `not_reported`, `cannot_determine`, `conflicting`
- verdict: `supported`, `partially_supported`, `contradicted`, `not_reported`, `cannot_determine`
- run status: `success`, `partial`, `cannot_determine`, `refused`, `failed`
