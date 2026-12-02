"""Source-section matching and coverage of explicitly requested split blocks."""

import re


def _section_title(title):
    return re.sub(r"[\s:]+", " ", title.casefold()).strip()


ABSTRACT_LABEL = re.compile(r"^\s*(?:a\s*b\s*s\s*t\s*r\s*a\s*c\s*t\b|摘\s*要)\s*[:：]?", re.I)
ABSTRACT_END = re.compile(
    r"^\s*(?:(?:\d+\.\s*)?(?:introduction|keywords?|index terms)\b|关键词|引言|"
    r"the editors[’'] summary of this article\b)", re.I)


def _structured_abstract_ids(paragraphs):
    """Recover first-page body paragraphs under a standalone, spatially aligned abstract label."""
    label_x = {}
    matched = set()
    for para in paragraphs:
        box = para.get("bbox")
        if para["page"] != 1 or not box:
            continue
        pid = para["pid"]
        source = pid.split(":", 1)[0]
        text = para["text"].strip()
        if ABSTRACT_LABEL.fullmatch(text):
            label_x[source] = box[0]
            continue
        if source not in label_x or abs(box[0] - label_x[source]) > 12:
            continue
        if ABSTRACT_END.match(text):
            del label_x[source]
        elif para["kind"] == "body":
            matched.add(pid)
    return matched


def _matches_scope(para, requested):
    if not requested:
        return True
    section = _section_title(para.get("section") or "")
    text = para.get("text") or ""
    number = re.fullmatch(r"(?:section\s+)?(\d+(?:\.\d+)*)", requested)
    if number:
        return bool(re.match(r"^" + re.escape(number[1]) + r"(?:\.|\s|$)", section))
    if requested in section:
        return True
    if requested == "abstract":
        return bool(para["page"] == 1 and ABSTRACT_LABEL.match(text) and not ABSTRACT_LABEL.fullmatch(text))
    return _section_title(text[:220]).startswith(requested)


def _scope_block_paragraphs(blocks, index):
    """Yield prepared blocks and their paragraph IDs in source reading order."""
    paragraphs = [para for para, *_ in index.paras]
    anchors = {}
    for i, paragraph in enumerate(paragraphs):
        for block in blocks:
            bounds = block["page_range"]
            title = _section_title(block["label"])
            if (block.get("run_in") and (not bounds or bounds[0] <= paragraph["page"] <= bounds[1])
                    and _section_title(paragraph["text"][:220]).startswith(title)):
                anchors.setdefault(i, title)
    abstract_ids = _structured_abstract_ids(paragraphs)
    for block in blocks:
        title = _section_title(block["label"])
        bounds = block["page_range"]
        active = None
        found = []
        for i, paragraph in enumerate(paragraphs):
            if bounds and not bounds[0] <= paragraph["page"] <= bounds[1]:
                active = None
                continue
            scope = (index.source_ids[i], paragraph.get("section"))
            if i in anchors:
                active = scope if title == anchors[i] else None
            elif active != scope:
                active = None
            if paragraph["kind"] in {"heading", "reference", "fragment"}:
                continue
            if (active == scope or _matches_scope(paragraph, title)
                    or (title == "abstract" and paragraph["pid"] in abstract_ids)):
                found.append(paragraph["pid"])
        yield block, found


def _scope_coverage(blocks, index, claims):
    if not blocks:
        return []
    grounded = set()
    for claim in claims:
        if not isinstance(claim, dict) or claim.get("support_status") not in {"supported", "partially_supported"}:
            continue
        for evidence in claim.get("evidence") or []:
            if not isinstance(evidence, dict):
                continue
            if (evidence.get("stance") == "supports" and evidence.get("match") in {"exact", "fuzzy"}
                    and evidence.get("page") is not None):
                grounded.update(evidence.get("pids") or [evidence.get("pid")])

    coverage = []
    for block, found in _scope_block_paragraphs(blocks, index):
        coverage.append({"label": block["label"], "page_range": block["page_range"],
                         "first_pid": found[0] if found else None, "with_evidence": any(pid in grounded for pid in found)})
    return coverage


