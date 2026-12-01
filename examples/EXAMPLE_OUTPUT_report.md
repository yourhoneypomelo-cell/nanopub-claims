# Nanopublication claims: case example-01

Status: **success**. 3 claims, all with located evidence

Source S1: Synthetic example passage (not a real paper) (2024), Example Author. Identifier: https://doi.org/10.0000/example. File sha256 6d5222171b70..., 1 pages, extracted with text.

| id | claim | relation | status | conf | evidence (page, paragraph) |
|-|-|-|-|-|-|
| C01 | In mice, compound X reduced tumour volume by 45% (p < 0.01). | decreases | supported | 1.00 | p.1 S1:p1.1 (exact) |
| C02 | Compound Y had no significant effect on tumour volume in mice. | not_associated_with | supported | 1.00 | p.1 S1:p1.1 (exact) |
| C03 | Compound X may act through inhibition of kinase Z. | decreases | supported | 0.90 | p.1 S1:p1.1 (exact) |

## Evidence

**C01** In mice, compound X reduced tumour volume by 45% (p < 0.01).
- direct_data, page 1, S1:p1.1, exact: "Treatment with compound X reduced tumour volume by 45% in mice (p < 0.01)"

**C02** Compound Y had no significant effect on tumour volume in mice.
- direct_statement, page 1, S1:p1.1, exact: "compound Y had no significant effect"

**C03** Compound X may act through inhibition of kinase Z.
- direct_statement, page 1, S1:p1.1, exact: "These results suggest that X may act through inhibition of kinase Z"


## Uncertainties

- C03 is hedged in the source: Compound X may act through inhibition of kinase Z.

## Change log

- none
