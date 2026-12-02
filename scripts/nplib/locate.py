"""Find an agent's quote in the extracted source and return the exact source span with its location.

Matching ignores case, spacing, punctuation, ligatures and PDF glyph noise (it compares letters and digits
only), so a quote copied from paper.md is found even when the PDF turned "<" into ",". The span returned
is always the source's own text; checks downstream read that span, never the agent's copy.
"""
import difflib
import re

from . import textnorm as tn

ELLIPSIS = re.compile(r"\s*(?:\.\.\.|…|\[\.\.\.\]|\(\.\.\.\))\s*")
AT_RE = re.compile(r"(?:(S\d+)\s*[:/]\s*)?p?\.?\s*(\d+)(?:\.(\d+))?", re.I)


def parse_at(at, default_sid="S1"):
    """'p4.3', 'S1:p4.3', '[p4.3]', 'page 4', 'p. 4', 4 -> (sid, page, n|None)."""
    if at is None or at == "":
        return None
    if isinstance(at, (int, float)):
        return default_sid, int(at), None
    s = str(at).strip().strip("[]()")
    m = re.match(r"(?:(S\d+)\s*[:/]\s*)?(?:page|pdf page|p\.|pp\.|第)?\s*(\d+)\s*(?:页)?$", s, re.I)
    if m:
        return (m.group(1) or default_sid).upper(), int(m.group(2)), None
    m = re.match(r"(?:(S\d+)\s*[:/]\s*)?p(\d+)\.(\d+)", s, re.I)
    if m:
        return (m.group(1) or default_sid).upper(), int(m.group(2)), int(m.group(3))
    m = AT_RE.search(s)
    if m:
        return (m.group(1) or default_sid).upper(), int(m.group(2)), int(m.group(3)) if m.group(3) else None
    return None


class Locator:
    def __init__(self, sources):
        self.sources = {d["source_id"]: d for d in sources}
        self.streams = {}
        for sid, d in self.sources.items():
            paras = [p for p in d["paragraphs"] if p["kind"] != "reference"]
            comp, owner = [], []
            for i, p in enumerate(paras):
                c, idx = tn.compact_map(p["text"])
                comp.append(c)
                owner += [(i, j) for j in idx]
            self.streams[sid] = {"paras": paras, "text": "".join(comp), "owner": owner, "comp": comp,
                                 "pid_index": {p["pid"]: i for i, p in enumerate(paras)}}

    # ------------------------------------------------------------ helpers
    def _hint_index(self, sid, page, n):
        st = self.streams.get(sid)
        if not st:
            return None
        if n is not None:
            i = st["pid_index"].get("%s:p%d.%d" % (sid, page, n))
            if i is not None:
                return i
        for i, p in enumerate(st["paras"]):
            if p["page"] == page:
                return i
        return None

    def _span(self, sid, a, b, quote):
        """Map compact stream offsets [a, b) back to source text."""
        st = self.streams[sid]
        (pi, ci), (pj, cj) = st["owner"][a], st["owner"][b - 1]
        cj += 1
        p_start, p_end = st["paras"][pi], st["paras"][pj]
        t_end = p_end["text"]
        # keep closing punctuation the quote also ends with ("%", ")", "]")
        tail = re.search(r"[%)\]’”\"']+$", quote.strip())
        if tail:
            for ch in tail.group(0):
                if cj < len(t_end) and t_end[cj] == ch:
                    cj += 1
        t_start = p_start["text"]
        head = re.match(r"^[(\[‘“\"']+", quote.strip())
        if head and ci > 0 and t_start[ci - 1] in head.group(0):
            ci -= 1
        # do not start or stop inside a Latin word
        while ci > 0 and t_start[ci - 1].isalnum() and t_start[ci].isalnum() and not tn.is_cjk(t_start[ci]):
            ci -= 1
        while cj < len(t_end) and t_end[cj - 1].isalnum() and t_end[cj].isalnum() and not tn.is_cjk(t_end[cj]):
            cj += 1
        if pi == pj:
            text = t_start[ci:cj]
        else:
            mid = [st["paras"][k]["text"] for k in range(pi + 1, pj)]
            text = " ".join([t_start[ci:]] + mid + [t_end[:cj]])
        return pi, ci, pj, cj, tn.collapse(text)

    def _record(self, sid, pi, ci, pj, cj, text, match, sim, quote, ambiguous=0):
        st = self.streams[sid]
        p = st["paras"][pi]
        d = self.sources[sid]
        labels = d.get("page_labels") or {}
        rec = {"source_id": sid, "pid": p["pid"], "page": p["page"],
               "page_label": labels.get(p["page"]) or labels.get(str(p["page"])),
               "section": p.get("section"), "paragraph_kind": p.get("kind"),
               "quote": text, "start": ci, "end": cj if pi == pj else len(p["text"]),
               "match": match, "similarity": round(sim, 3)}
        if pj != pi:
            q = st["paras"][pj]
            rec["end_pid"] = q["pid"]
            rec["end_offset"] = cj
            if q["page"] != p["page"]:
                rec["pages"] = [p["page"], q["page"]]
        if ambiguous > 1:
            rec["ambiguous_matches"] = ambiguous
        if tn.compact(quote) != tn.compact(text) or match == "fuzzy":
            rec["agent_quote"] = quote
        if p.get("bbox"):
            rec["bbox"] = p["bbox"]
        return rec

    # ------------------------------------------------------------ main entry
    def locate(self, quote, at=None, prefer_pages=None):
        """Return (evidence record or None, diagnostic). Diagnostic names the closest passage when not found."""
        quote = tn.collapse(quote or "").strip()
        if not quote:
            return None, {"reason": "empty quote"}
        parts = [p for p in ELLIPSIS.split(quote) if tn.compact(p)]
        if len(parts) > 1:
            return self._locate_elided(parts, quote, at, prefer_pages)
        hint = parse_at(at)
        sids = list(self.streams)
        if hint and hint[0] in self.streams:
            sids = [hint[0]] + [s for s in sids if s != hint[0]]
        q = tn.compact(quote)
        best = None
        if len(q) >= 3:
            for sid in sids:
                st = self.streams[sid]
                hits, start = [], st["text"].find(q)
                while start >= 0 and len(hits) < 50:
                    hits.append(start)
                    start = st["text"].find(q, start + 1)
                if not hits:
                    continue
                anchor = self._hint_index(sid, hint[1], hint[2]) if hint and hint[0] == sid else None

                def dist(h):
                    pi = st["owner"][h][0]
                    page = st["paras"][pi]["page"]
                    d1 = abs(pi - anchor) if anchor is not None else 0
                    d2 = 0 if not prefer_pages or page in prefer_pages else 1
                    return (d1, d2, h)
                h = min(hits, key=dist)
                pi, ci, pj, cj, text = self._span(sid, h, h + len(q), quote)
                literal = tn.collapse(quote).lower() in tn.collapse(st["paras"][pi]["text"]).lower()
                best = self._record(sid, pi, ci, pj, cj, text, "exact" if literal else "normalized", 1.0, quote,
                                    ambiguous=len(hits))
                break
        if best:
            return best, {}
        if len(q) >= 12:
            pair = self._continuation(q, quote, sids)
            if pair:
                return pair, {}
        return self._fuzzy(quote, q, hint, sids, prefer_pages)

    def _continuation(self, q, quote, sids):
        """A sentence that runs from one page or column into the next, with captions printed in between."""
        for sid in sids:
            st = self.streams[sid]
            for i, p in enumerate(st["paras"]):
                nxt = p.get("continues_to")
                j = st["pid_index"].get(nxt) if nxt else None
                if j is None:
                    continue
                a, b = st["comp"][i], st["comp"][j]
                pos = (a + b).find(q)
                if pos < 0 or pos >= len(a) or pos + len(q) <= len(a):
                    continue
                # map back: start inside paragraph i, end inside paragraph j
                base_i = sum(len(c) for c in st["comp"][:i])
                base_j = sum(len(c) for c in st["comp"][:j])
                start_off = base_i + pos
                end_off = base_j + (pos + len(q) - len(a))
                (pi, ci), (pj, cj) = st["owner"][start_off], st["owner"][end_off - 1]
                cj += 1
                t_i, t_j = st["paras"][pi]["text"], st["paras"][pj]["text"]
                text = tn.collapse(t_i[ci:] + " " + t_j[:cj])
                return self._record(sid, pi, ci, pj, cj, text, "normalized", 1.0, quote)
        return None

    def _locate_elided(self, parts, quote, at, prefer_pages):
        recs = []
        for part in parts:
            r, diag = self.locate(part, at, prefer_pages)
            if not r:
                return None, dict(diag, reason="part not found: " + part[:80])
            recs.append(r)
            at = r["pid"]
        first, last = recs[0], recs[-1]
        if all(r["pid"] == first["pid"] for r in recs) and all(recs[i]["start"] <= recs[i + 1]["start"]
                                                                for i in range(len(recs) - 1)):
            sid = first["source_id"]
            st = self.streams[sid]
            p = st["paras"][st["pid_index"][first["pid"]]]
            text = tn.collapse(p["text"][first["start"]:last["end"]])
            if len(text) <= 1.8 * sum(len(r["quote"]) for r in recs) + 40:
                rec = dict(first, quote=text, end=last["end"], match="elided",
                           similarity=min(r["similarity"] for r in recs), agent_quote=quote)
                return rec, {}
        rec = dict(first, match="elided", agent_quote=quote, parts=recs[1:])
        return rec, {}

    def _fuzzy(self, quote, q, hint, sids, prefer_pages):
        if len(q) < 12:
            return None, {"reason": "quote too short to match approximately", "similarity": 0}
        cands = []
        for sid in sids:
            st = self.streams[sid]
            for i, c in enumerate(st["comp"]):
                if not c:
                    continue
                page = st["paras"][i]["page"]
                pri = 0
                if hint and hint[0] == sid and page == hint[1]:
                    pri = -2
                elif prefer_pages and page in prefer_pages:
                    pri = -1
                cands.append((pri, sid, i))
        cands.sort()
        best = (0.0, None)
        L = len(q)
        offsets = {}
        for sid in sids:
            st = self.streams[sid]
            acc = 0
            for i, c in enumerate(st["comp"]):
                offsets[(sid, i)] = acc
                acc += len(c)
        for pri, sid, i in cands:
            st = self.streams[sid]
            # include the next paragraph only when it is the same text block's continuation (not a caption)
            nxt = st["comp"][i + 1] if i + 1 < len(st["comp"]) else ""
            if nxt and (st["paras"][i + 1]["kind"] != "body" or st["paras"][i]["kind"] != "body"
                        or st["paras"][i + 1].get("section") != st["paras"][i].get("section")):
                nxt = ""
            c = st["comp"][i] + nxt
            sm = difflib.SequenceMatcher(None, q, c, autojunk=False)
            if sm.real_quick_ratio() < 0.3 and len(c) < L:
                continue
            m = sm.find_longest_match(0, L, 0, len(c))
            if m.size < min(10, L // 3):
                continue
            s0 = max(0, m.b - m.a)
            for s in (s0, max(0, s0 - L // 10)):
                for ln in (L, int(L * 1.1), int(L * 0.92)):
                    w = c[s:s + ln]
                    if not w:
                        continue
                    r = difflib.SequenceMatcher(None, q, w, autojunk=False).ratio()
                    if r > best[0]:
                        best = (r, (sid, i, s, len(w)))
            if best[0] >= 0.97:
                break
        sim, where = best
        if where is None:
            return None, {"reason": "no similar passage", "similarity": 0}
        sid, i, s, ln = where
        base = offsets[(sid, i)]
        a, b = base + s, min(base + s + ln, len(self.streams[sid]["text"]))
        pi, ci, pj, cj, text = self._span(sid, a, b, quote)
        rec = self._record(sid, pi, ci, pj, cj, text, "fuzzy", sim, quote)
        if sim >= 0.86:
            return rec, {}
        return None, {"reason": "not found verbatim", "similarity": round(sim, 2), "closest": rec}

    def find(self, phrase, page=None, limit=6, width=320):
        """Paragraphs that contain the phrase (or most of its words), with a snippet."""
        q = tn.compact(phrase)
        toks = [t for t in tn.tokens(phrase) if len(t) > 1]
        out = []
        for sid, st in self.streams.items():
            for i, p in enumerate(st["paras"]):
                if page and p["page"] != page:
                    continue
                c = st["comp"][i]
                score = 0.0
                pos = c.find(q) if q else -1
                if pos >= 0:
                    score = 10.0
                elif toks:
                    pt = set(tn.tokens(p["text"]))
                    score = sum(1 for t in toks if t in pt) / len(toks) * 5
                if score >= 2.5:
                    out.append((score, sid, i, pos))
        out.sort(key=lambda x: (-x[0], x[1], x[2]))
        rows = []
        for score, sid, i, pos in out[:limit]:
            p = self.streams[sid]["paras"][i]
            text = p["text"]
            if pos >= 0:
                orig = self.streams[sid]["owner"][sum(len(c) for c in self.streams[sid]["comp"][:i]) + pos][1]
                a = max(0, orig - width // 3)
            else:
                a = 0
            snippet = tn.collapse(text[a:a + width])
            rows.append({"pid": p["pid"], "page": p["page"], "section": p.get("section"), "kind": p["kind"],
                         "exact": score >= 10, "text": ("..." if a else "") + snippet +
                         ("..." if a + width < len(text) else "")})
        return rows
