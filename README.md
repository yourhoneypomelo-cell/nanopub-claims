# nanopub-claims：科研断言拆解、证据绑定与 Nanopublication 导出 Skill

参赛题目：阅读14｜Nanopublication（product-arena-09-0e8befd4）。

把论文段落拆成可单独判断真假的断言，每条断言绑定原文中最小的逐字证据片段（页码 + 段落 id），记录来源元数据（标题、作者、年份、DOI/arXiv、版本、文件 sha256），用可复现的规则做质量检查，最后导出 `result.json` 和 nanopublication TriG / JSON-LD / CSV。

- Agent 入口：[SKILL.md](SKILL.md)
- 字段字典：[docs/FIELDS.md](docs/FIELDS.md)；质量规则：[docs/QUALITY_RULES.md](docs/QUALITY_RULES.md)；方法与限制：[docs/METHOD.md](docs/METHOD.md)；实测增益：[docs/GAIN.md](docs/GAIN.md)；机器校验与人工判断的分界：[docs/MACHINE_VS_HUMAN.md](docs/MACHINE_VS_HUMAN.md)
- 受控词表：[resources/vocab.json](resources/vocab.json)
- 示例（合成段落，非正式案例结果）：[examples/](examples/)

## 快速使用

```bash
python3 scripts/np.py prepare --input /input --work /app/work --output /app/output
# Agent 读 /app/work/hints.md、sections.md（或 items.md），按段落用 show 看、用 apply 写：
python3 scripts/np.py show S1:p1.6
# 将带真实引用的 JSON 草稿另存为 UTF-8，再导入。
python3 scripts/np.py apply /app/work/batch.json
python3 scripts/np.py finalize        # 完成结果和导出。prepare、add 和 apply 会先保存阶段结果。
python3 scripts/selftest.py           # 自测，期望 "failed": 0
```

可用 `np.py scope "Results" --pages 3-8` 按章节和页码定位。优先读相关段落，核对表格列名、单位和原页。
扫描件使用自动 OCR，并在需要时核对页面图像。`result.json` 由脚本生成。
草稿字段参见 [Skill 中的最小示例](SKILL.md) 和 [合成材料示例](examples/)。

文本输入可用 Python 标准库处理。PDF 解析至少需要 PyMuPDF、Poppler 的 `pdftotext`、pdfplumber 或 pypdf 之一。
页面图像需要 PyMuPDF 或 Poppler 的 `pdftoppm`，扫描件 OCR 还需要 Tesseract 及对应语言数据。
如有 rdflib，脚本会用它进一步校验 TriG。
