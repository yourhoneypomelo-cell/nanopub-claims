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
python3 scripts/np.py apply - <<'EOF'
{"claims": [{"from": "S1:p1.6#5a"}, {"from": "S1:p1.6#5b"}]}
EOF
python3 scripts/np.py finalize        # 唯一会写 /app/output/result.json 的命令
python3 scripts/selftest.py           # 自测，期望 "failed": 0
```

不要打开 `paragraphs.md` / `candidates.md`（整篇文本会撑满上下文），不要手写 `result.json`，不要自己跑 OCR。

依赖：Python 3.8+ 标准库即可运行；装有 PyMuPDF / pdftotext / pdfplumber / pypdf / tesseract / rdflib 时自动使用。
