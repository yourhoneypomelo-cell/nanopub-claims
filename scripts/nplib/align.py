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


class Index:
    def __init__(self, docs):
        self.paras = []
        for d in docs:
            for p in d["paragraphs"]:
                comp, idx = tn.compact_map(p["text"])
                self.paras.append((p, comp, idx, set(tn.tokens(p["text"]))))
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
                if p["page"] == self.paras[i][0]["page"] or p["kind"] == "caption":
                    out.append(p["text"])
            return out
        text.context = context
        return text

    def neighbours(self, pid, k=1):
        i = self.by_pid.get(pid)
        if i is None:
            return []
        return [self.paras[j][0] for j in range(max(0, i - k), min(len(self.paras), i + k + 1))]

    # -------------------------------------------------------------- search
    def search(self, query, top=8, kinds=None):
        q = tn.tokens(query)
        if not q:
            return []
        qs = set(q)
        scores = []
        n = len(self.paras) or 1
        df = {}
        for _, _, _, toks in self.paras:
            for t in qs & toks:
                df[t] = df.get(t, 0) + 1
        import math
        for i, (p, comp, _, toks) in enumerate(self.paras):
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
    def locate(self, quote, hint_pid=None):
        qc = tn.compact(quote)
        res = {"match": "not_found", "similarity": 0.0, "pid": None, "page": None, "span": None, "pids": []}
        if len(qc) < 6:
            res["reason"] = "quote too short to locate"
            return res
        order = list(range(len(self.paras)))
        if hint_pid in self.by_pid:
            h = self.by_pid[hint_pid]
            order.sort(key=lambda i: abs(i - h))
        # exact within a paragraph
        for i in order:
            p, comp, idx, _ = self.paras[i]
            k = comp.find(qc)
            if k >= 0:
                res.update(match="exact", similarity=1.0, pid=p["pid"], page=p["page"], pids=[p["pid"]],
                           span=_span(p["text"], idx, k, k + len(qc)), char_start=idx[k],
                           char_end=idx[k + len(qc) - 1] + 1)
                return res
        # exact across a paragraph/page boundary
        for i in order:
            if i + 1 >= len(self.paras):
                continue
            p1, c1, i1, _ = self.paras[i]
            p2, c2, i2, _ = self.paras[i + 1]
            joined = c1 + c2
            k = joined.find(qc)
            if k >= 0 and k < len(c1) < k + len(qc):
                s1 = _span(p1["text"], i1, k, len(c1))
                s2 = _span(p2["text"], i2, 0, k + len(qc) - len(c1))
                res.update(match="exact", similarity=1.0, pid=p1["pid"], page=p1["page"], pids=[p1["pid"], p2["pid"]],
                           span=(s1 + " " + s2).strip(), cross_boundary=True)
                return res
        # fuzzy: compare against windows of candidate paragraphs found by token search
        best = (0.0, None, None, None)
        cands = self.search(quote, top=12)
        if hint_pid and self.get(hint_pid):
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
            res.update(match="fuzzy", similarity=round(r, 3), pid=p["pid"], page=p["page"], pids=[p["pid"]],
                       span=_span(p["text"], idx, a, b))
        else:
            res["similarity"] = round(r, 3)
            if p is not None:
                res["closest_pid"] = p["pid"]
        return res

    def sentence_of(self, pid, span):
        """The sentence(s) of the paragraph that contain the span (for context)."""
        p = self.get(pid)
        if not p or not span:
            return None
        sc = tn.compact(span)
        out = []
        for s in tn.sentences(p["text"]):
            c = tn.compact(s)
            if c and (c in sc or sc[:40] in c or sc[-40:] in c):
                out.append(s)
        return " ".join(out) if out else None
