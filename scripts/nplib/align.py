"""Locate evidence quotes in the extracted paragraphs.

A quote is matched in three tiers, and the tier is recorded:
  exact      - the quote's alphanumeric skeleton occurs in one paragraph (or two consecutive ones);
  fuzzy      - best window with similarity >= FUZZY_MIN; the quote is replaced by the source span;
  not_found  - nothing close enough; the evidence is marked unverified and never counted as support.
The returned span is cut from the original paragraph text, so what is reported is what the paper says.
"""
import difflib
import re

from . import textnorm as tn

FUZZY_MIN = 0.88


def _span(text, idx, start, end):
    if not idx:
        return ""
    a = idx[start]
    b = idx[min(end, len(idx)) - 1] + 1
    while a > 0 and text[a - 1].isalnum():
        a -= 1
    if a > 0 and text[a].isdigit() and text[a - 1] in "+-−." and (
            a == 1 or not text[a - 2].isalnum()):
        a -= 1
    while b < len(text) and text[b].isalnum():
        b += 1
    while b < len(text) and text[b] in "%‰)]°" and (b + 1 == len(text) or not text[b + 1].isalnum()):
        b += 1
    # Chinese has no spaces between words: a span that begins or ends inside a word ("细总结了" for
    # "详细总结了") does not read as the paper's words; extend to the word boundary around it
    def _cjk(c):
        return "㐀" <= c <= "鿿" or "＀" <= c <= "￯"
    if a < b and any(_cjk(c) for c in text[a:b]):
        k = a
        while k > 0 and a - k < 8 and _cjk(text[k - 1]):
            k -= 1
        if k < a and (k == 0 or not (text[k - 1].isalnum() or _cjk(text[k - 1]))):
            a = k
        k = b
        while k < len(text) and k - b < 8 and _cjk(text[k]):
            k += 1
        if k > b and (k == len(text) or not (text[k].isalnum() or _cjk(text[k]))):
            b = k
    return text[a:b].strip()


def _continuation_text(left, right, *, split_word=False):
    if split_word:
        return left.removesuffix("-") + right
    separator = "" if re.match("[一-鿿]", right) else " "
    return left + separator + right


def _paragraph_location(paragraph):
    """A legacy merged paragraph has no offsets identifying the page of a particular quote."""
    if len(paragraph.get("spans_pages") or []) > 1:
        return {"page": None, "pages": paragraph["spans_pages"],
                "location_uncertainty": "Re-run prepare to recover the exact page from this merged paragraph."}
    return {"page": paragraph["page"]}


def _whole_short_span(text, quote, start, end):
    before = text[start - 1] if start else ""
    after = text[end:end + 1]
    if quote[0].isalnum() and (before.isalnum() or before == "_"):
        return False
    if quote[0].isdigit() and before and before in "+-−.,":
        return False
    if quote[-1].isalnum() and (after.isalnum() or after in {"_", "%", "‰"}):
        return False
    return not (quote[-1].isdigit() and after in {".", ","} and text[end + 1:end + 2].isdigit())


class Index:
    def __init__(self, docs):
        self.paras = []
        self.doc_ids = []
        self.source_ids = []
        for doc_id, d in enumerate(docs):
            for p in d["paragraphs"]:
                comp, idx = tn.compact_map(p["text"])
                self.paras.append((p, comp, idx, set(tn.tokens(p["text"]))))
                self.doc_ids.append(doc_id)
                self.source_ids.append(d.get("source_id") or p["pid"].partition(":")[0])
        self.by_pid = {p["pid"]: i for i, (p, _, _, _) in enumerate(self.paras)}

    def get(self, pid):
        i = self.by_pid.get(pid)
        return self.paras[i][0] if i is not None else None

    def text_fn(self):
        """Function pid -> paragraph text, with .context(pid) giving the table caption and nearby rows."""
        def text(pid):
            return (self.get(pid) or {}).get("text")

        def context(pid):
            i = self.by_pid.get(pid)
            if i is None:
                return []
            out = []
            for j in range(max(0, i - 12), min(len(self.paras), i + 4)):
                p = self.paras[j][0]
                if self.doc_ids[j] == self.doc_ids[i] and (
                        p["page"] == self.paras[i][0]["page"] or p["kind"] == "caption"):
                    out.append(p["text"])
            return out
        text.context = context
        return text

    def neighbours(self, pid, k=1):
        i = self.by_pid.get(pid)
        if i is None:
            return []
        return [self.paras[j][0] for j in range(max(0, i - k), min(len(self.paras), i + k + 1))
                if self.doc_ids[j] == self.doc_ids[i]]

    # -------------------------------------------------------------- search
    def search(self, query, top=8, kinds=None, source_id=None):
        q = tn.tokens(query)
        if not q:
            return []
        qs = set(q)
        scores = []
        indexes = [i for i, sid in enumerate(self.source_ids) if source_id is None or sid == source_id]
        n = len(indexes) or 1
        df = {}
        for i in indexes:
            _, _, _, toks = self.paras[i]
            for t in qs & toks:
                df[t] = df.get(t, 0) + 1
        import math
        for i in indexes:
            p, comp, _, toks = self.paras[i]
            if kinds and p["kind"] not in kinds:
                continue
            s = sum(math.log(1 + n / df[t]) for t in qs & toks)
            if s > 0:
                qc = tn.compact(query)
                if len(qc) > 12 and qc in comp:
                    s += 10
                scores.append((s / (1 + 0.002 * len(p["text"])), i))
        scores.sort(reverse=True)
        return [self.paras[i][0] for _, i in scores[:top]]

    # -------------------------------------------------------------- locate
    def locate(self, quote, hint_pid=None, source_id=None, *, exact_at_hint=False):
        qc = tn.compact(quote)
        res = {"match": "not_found", "similarity": 0.0, "pid": None, "page": None, "span": None, "pids": []}
        if exact_at_hint:
            return self._locate_resolved_quote(quote, qc, hint_pid, source_id, res)
        if len(qc) < 6:
            res["reason"] = "quote too short to locate"
            return res
        h = self.by_pid.get(hint_pid)
        if h is not None:
            if source_id is not None and source_id != self.source_ids[h]:
                res["reason"] = "source identifier disagrees with the paragraph reference"
                return res
            source_id = self.source_ids[h]
        order = [i for i, sid in enumerate(self.source_ids) if source_id is None or sid == source_id]
        if h is not None:
            order.sort(key=lambda i: abs(i - h))
        # exact within a paragraph
        for i in order:
            p, comp, idx, _ = self.paras[i]
            k = comp.find(qc)
            if k >= 0:
                res.update(match="exact", similarity=1.0, pid=p["pid"], pids=[p["pid"]],
                           span=_span(p["text"], idx, k, k + len(qc)), char_start=idx[k],
                           char_end=idx[k + len(qc) - 1] + 1, **_paragraph_location(p))
                return res
        # exact across a paragraph/page boundary
        for i in order:
            p1, c1, i1, _ = self.paras[i]
            continuation = self.by_pid.get(p1.get("continues_to"), i + 1)
            for j in dict.fromkeys((continuation, i + 1)):
                if not i < j < len(self.paras) or self.doc_ids[i] != self.doc_ids[j]:
                    continue
                p2, c2, i2, _ = self.paras[j]
                k = (c1 + c2).find(qc)
                if k < 0 or not k < len(c1) < k + len(qc):
                    continue
                s1 = _span(p1["text"], i1, k, len(c1))
                s2 = _span(p2["text"], i2, 0, k + len(qc) - len(c1))
                split_word = p1.get("continues_to") == p2["pid"] and p1["text"].endswith("-")
                location = _paragraph_location(p1)
                next_location = _paragraph_location(p2)
                if next_location.get("location_uncertainty"):
                    location.update(page=None, location_uncertainty=next_location["location_uncertainty"])
                pages = p1.get("spans_pages") or [p1["page"]]
                next_pages = p2.get("spans_pages") or [p2["page"]]
                location["pages"] = list(dict.fromkeys([*pages, *next_pages]))
                res.update(match="exact", similarity=1.0, pid=p1["pid"], pids=[p1["pid"], p2["pid"]],
                           span=_continuation_text(s1, s2, split_word=split_word), cross_boundary=True, **location)
                return res
        # fuzzy: compare against windows of candidate paragraphs found by token search
        best = (0.0, None, None, None)
        cands = self.search(quote, top=12, source_id=source_id)
        if h is not None:
            cands = [self.get(hint_pid)] + cands
        for p in cands:
            i = self.by_pid[p["pid"]]
            _, comp, idx, _ = self.paras[i]
            if not comp:
                continue
            L = len(qc)
            sm = difflib.SequenceMatcher(None, comp, qc, autojunk=False)
            blocks = [b for b in sm.get_matching_blocks() if b.size > 0]
            starts = {max(0, b.a - b.b) for b in blocks[:40]} or {0}
            for st in starts:
                for ln in (L, int(L * 0.95), int(L * 1.05)):
                    win = comp[st:st + ln]
                    r = difflib.SequenceMatcher(None, win, qc, autojunk=False).ratio()
                    if r > best[0]:
                        best = (r, p, st, st + ln)
        r, p, a, b = best
        if p is not None and r >= FUZZY_MIN:
            i = self.by_pid[p["pid"]]
            _, comp, idx, _ = self.paras[i]
            res.update(match="fuzzy", similarity=round(r, 3), pid=p["pid"], pids=[p["pid"]],
                       span=_span(p["text"], idx, a, b), **_paragraph_location(p))
        else:
            res["similarity"] = round(r, 3)
            if p is not None:
                res["closest_pid"] = p["pid"]
        return res

    def _locate_resolved_quote(self, quote, compact, hint_pid, source_id, result):
        """Bind a short quote already resolved from an explicit clause to its cited paragraph."""
        if not compact:
            result["reason"] = "empty or non-alphanumeric clause"
            return result
        hint = self.by_pid.get(hint_pid)
        if hint is None:
            result["reason"] = "no such cited paragraph"
            return result
        if source_id is not None and source_id != self.source_ids[hint]:
            result["reason"] = "source identifier disagrees with the paragraph reference"
            return result
        paragraph = self.paras[hint][0]
        text = paragraph["text"]
        spans = [(m.start(), m.end()) for m in re.finditer(re.escape(quote), text)
                 if _whole_short_span(text, quote, m.start(), m.end())]
        if len(spans) != 1:
            result["reason"] = "clause is missing or ambiguous in the cited paragraph"
            return result
        start, end = spans[0]
        result.update(match="exact", similarity=1.0, pid=hint_pid, pids=[hint_pid],
                      span=text[start:end], char_start=start, char_end=end, **_paragraph_location(paragraph))
        return result

    def sentence_of(self, pid, span):
        """The sentence(s) of the paragraph that contain the span (for context)."""
        p = self.get(pid)
        if not p or not span:
            return None
        text = p["text"]
        prev, following = self.get(p.get("continues_from")), self.get(p.get("continues_to"))
        if prev:
            text = _continuation_text(prev["text"], text, split_word=prev["text"].endswith("-"))
        if following:
            text = _continuation_text(text, following["text"], split_word=text.endswith("-"))
        sc = tn.compact(span)
        out = []
        for s in tn.sentences(text):
            c = tn.compact(s)
            if c and (c in sc or sc[:40] in c or sc[-40:] in c):
                out.append(s)
        return " ".join(out) if out else None
