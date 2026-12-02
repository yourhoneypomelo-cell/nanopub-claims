"""Text normalisation shared by extraction, alignment and checks (stdlib only)."""
import re
import unicodedata

_PUNCT_MAP = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "″": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-",
    "―": "-", "−": "-", "­": "", "​": "", "﻿": "",
    " ": " ", " ": " ", " ": " ",
}

_CJK = re.compile("[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_WORD = re.compile(r"[a-z0-9]+(?:[.'][a-z0-9]+)*")

STOP = set("""a an the of in on at to for from by with and or as is are was were be been being this that
these those it its we our their there which who whom whose than then into onto over under between among
via per not no can may might could would should will shall do does did has have had also such both either
""".split())

HEDGES = ["may", "might", "could", "suggest", "suggests", "suggested", "likely", "possibly", "possible",
          "potentially", "potential", "appear", "appears", "seem", "seems", "putative", "presumably",
          "hypothesize", "hypothesise", "hypothesis", "indicate", "indicates", "speculate", "expected", "expect",
          "predicted", "would", "probably", "presumably", "perhaps", "tentative", "unclear", "remains to be",
          "可能", "或许", "也许", "推测", "提示", "似乎", "假设", "疑似"]
NEGATIONS = ["not", "no", "never", "neither", "nor", "without", "none", "fail", "failed", "fails",
             "absence", "absent", "lack", "lacks", "unable", "cannot", "insignificant", "n.s.",
             "未", "不", "没有", "无", "并非", "缺乏"]

NUM_RE = re.compile(r"(?<![a-z])[-+]?\d+(?:[.,]\d+)*")


_COMBINING_GAP = re.compile("([A-Za-z])\s+([̀-ͯ])")
_SPACING_DIACRITIC = re.compile("([A-Za-z])\s*([¨´ˆ˜¸ˇ˘])\s*")
_SPACING_TO_COMBINING = {"¨": "̈", "´": "́", "ˆ": "̂", "˜": "̃",
                         "¸": "̧", "ˇ": "̌", "˘": "̆"}


def clean(s):
    """Unicode-normalise and unify quotes/dashes; keeps case and spacing."""
    if not s:
        return ""
    s = _COMBINING_GAP.sub(lambda m: m.group(1) + m.group(2), s)
    s = _SPACING_DIACRITIC.sub(lambda m: m.group(1) + _SPACING_TO_COMBINING[m.group(2)], s)
    s = unicodedata.normalize("NFC", s)
    s = unicodedata.normalize("NFKC", s)
    return "".join(_PUNCT_MAP.get(c, c) for c in s)


def collapse(s):
    return re.sub(r"\s+", " ", clean(s)).strip()


_LIG_WORDS = re.compile(r"\b([A-Za-z]*?(?:ffi|ffl|fi|fl|ff)) ([a-z]+)\b")


def fix_ligature_splits(text):
    """Rejoin words that PDF extraction broke after a ligature: ``fi ndings`` -> ``findings``.

    Joined only when the left part ends in fi/fl/ff and the left part alone is not a common word
    (``if``, ``of`` cannot match since they do not end in a ligature pair except ``off``).
    """
    keep_left = {"off", "staff", "stuff", "cliff", "chef", "if"}

    def rep(m):
        left, right = m.group(1), m.group(2)
        if left.lower() in keep_left or len(right) < 2:
            return m.group(0)
        return left + right
    text = _LIG_WORDS.sub(rep, text)
    # one-letter tails: "scientifi c", "speci c" are left after the word: join only known endings
    return re.sub(r"\b([A-Za-z]{3,}(?:fi|fl))\s(c|cs|ce|ed|er|es|y|ly)\b", lambda m: m.group(1) + m.group(2), text)


def dehyphenate(text):
    """Join words split across lines (``exam-\\nple`` -> ``example``) and unwrap lines."""
    text = clean(text).replace("\r", "")
    text = re.sub(r"([a-z])-\n([a-z])", r"\1\2", text)
    # a line break or a stray space between two CJK characters is not a word space in Chinese text
    text = re.sub("(?<=[　-〿一-鿿＀-￯])[ \t]*\n[ \t]*(?=[　-〿一-鿿＀-￯])",
                  "", text)
    text = re.sub(r"[ \t]*\n[ \t]*", " ", text)
    text = re.sub("(?<=[一-鿿]) (?=[一-鿿])", "", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def compact_map(s):
    """Keep only alphanumerics (incl. CJK), lower-cased; return (compact, index map to original)."""
    out, idx = [], []
    for i, ch in enumerate(s or ""):
        n = unicodedata.normalize("NFKC", _PUNCT_MAP.get(ch, ch)).lower()
        for c in n:
            if c.isalnum():
                out.append(c)
                idx.append(i)
    return "".join(out), idx


def compact(s):
    return compact_map(s)[0]


def tokens(s):
    """Content tokens: latin words (no stop words) plus CJK character bigrams."""
    s = clean(s).lower()
    toks = [w for w in _WORD.findall(s) if w not in STOP and (len(w) > 1 or w.isdigit())]
    cjk = "".join(_CJK.findall(s))
    toks += [cjk[i:i + 2] for i in range(len(cjk) - 1)]
    return toks


_NUM_CORE = r"\d+(?:,\d{3})*(?:\.\d+)?(?:\s*%)?"


def _canon_num(tok):
    tok = tok.lstrip("+-−").replace(" ", "")
    pct = tok.endswith("%")
    tok = tok.rstrip("%")
    # split a run that holds a thousands group plus decimals, e.g. 1,841.3 -> 1841.3
    tok = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", tok)
    if tok.count(".") > 1:  # European decimal commas
        tok = tok.replace(".", "").replace(",", ".")
    else:
        tok = tok.replace(",", ".")
    return tok + ("%" if pct else "")


def numbers(s):
    """Numbers as canonical strings: thousands separators removed, decimal comma -> dot, % kept."""
    return [_canon_num(m) for m in re.findall(_NUM_CORE, clean(s).lower().replace("−", "-")) if re.search(r"\d", m)]


def verbatim_numbers(s):
    """Numbers as written, normalised only for whitespace and Unicode: '28.54%', '1,841', '0.32'."""
    s = unicodedata.normalize("NFKC", str(s or "")).replace("−", "-")
    return [re.sub(r"\s+", "", m) for m in re.findall(_NUM_CORE, s)]


def has_any(s, words):
    low = clean(s).lower()
    found = []
    for w in words:
        if _CJK.search(w):
            if w in low:
                found.append(w)
        elif re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low):
            found.append(w)
    return found


_ABBR = ("e.g.", "i.e.", "et al.", "fig.", "figs.", "eq.", "eqs.", "ref.", "refs.", "vs.", "approx.",
         "no.", "vol.", "cf.", "ca.", "resp.", "sect.", "tab.", "suppl.", "dr.", "prof.", "inc.", "co.")


def sentences(s):
    """Split into sentences; protects common abbreviations, decimals and initials."""
    s = collapse(s)
    out, start, i, n = [], 0, 0, len(s)
    while i < n:
        ch = s[i]
        if ch in "。！？；!?;":
            out.append(s[start:i + 1]); start = i + 1
        elif ch == "." and i + 1 < n and s[i + 1] == " ":
            tail = s[max(start, i - 8):i + 1].lower()
            prev = s[start:i].split(" ")[-1] if s[start:i] else ""
            nxt = s[i + 2:i + 3]
            abbr = any(tail.endswith(" " + a) or tail == a or tail.endswith("(" + a) for a in _ABBR)
            initial = len(prev) == 1 and prev.isupper()
            if not abbr and not initial and (nxt.isupper() or nxt.isdigit() or nxt in "([\"'" or ord(nxt or "a") > 0x2e80):
                out.append(s[start:i + 1]); start = i + 1
        i += 1
    out.append(s[start:])
    return [x.strip() for x in out if x.strip()]


_CLAUSE_SPLIT = re.compile(r"(?<=[,;:])\s+(?=(?:and|but|while|whereas|which|although|though|suggesting|"
                           r"indicating|with|as|whereby|thereby|respectively)\b)|(?<=;)\s+|"
                           "(?<=[，；])")


def clauses(sentence):
    """Split one sentence into clauses at coordinating/contrast points. Each clause is an exact substring of
    the sentence, so a clause reference can be turned back into verbatim text. Short pieces (< 4 words)
    are merged into the previous clause."""
    parts = [p for p in _CLAUSE_SPLIT.split(sentence) if p and p.strip()]
    out = []
    for p in parts:
        lead = re.match(r"(and|or|but)\b", p.strip(), re.I)
        # ", and X" starts a clause only if X has its own verb or a number (else it closes a list)
        list_tail = lead and lead.group(1).lower() in ("and", "or") and not _CLAUSE_VERB.search(p) and not \
            re.search(r"\d", p)
        # the previous clause must hold its own verb; "changes in weather, land use," does not, so the
        # next piece continues it (a list), not a new clause
        prev_incomplete = out and not _CLAUSE_VERB.search(re.sub(r"^(while|whereas|and|but)\s+", "", out[-1],
                                                                   flags=re.I))
        if out and (word_count(p) < 4 or list_tail or prev_incomplete):
            out[-1] = out[-1] + " " + p
        else:
            out.append(p)
    return [p.strip() for p in out] or [sentence]


_CLAUSE_VERB = re.compile(r"\b(is|are|was|were|be|been|has|have|had|do|does|did|can|cannot|could|may|might|must|"
                          r"should|will|would|shows?|showed|found|finds?|increase[sd]?|decrease[sd]?|reduce[sd]?|"
                          r"decline[sd]?|cause[sd]?|lead[s]?|led|explain[s]?|indicate[sd]?|suggest[s]?|"
                          r"demonstrate[sd]?|reveal(ed|s)?|observed|remain(ed|s)?|occur(s|red)?|appear(s|ed)?|"
                          r"differ(s|ed)?|target(s|ed)?|exceed(s|ed)?|provide[sd]?|require[sd]?|yield(s|ed)?|"
                          r"deployed|measured|estimated|used|obtained|achieved|outperform(s|ed)?|improve[sd]?|"
                          r"contribute[sd]?|depend(s|ed)?|affect(s|ed)?|vary|varie[sd]|declined|rose|fell|"
                          r"comprised|consist(s|ed)?|target|look|study|studied|exhibit(s|ed)?|reach(es|ed)?|"
                          r"\w+ly\s+\w+ed)\b", re.I)


def clause_ref_text(paragraph_text, ref):
    """'5' -> sentence 5; '5b' -> clause b of sentence 5; '5b-c' -> clauses b..c joined as they appear."""
    m = re.fullmatch(r"(\d+)([a-z])?(?:-([a-z]))?", str(ref).strip())
    if not m:
        return None
    sents = sentences(paragraph_text)
    si = int(m.group(1)) - 1
    if not 0 <= si < len(sents):
        return None
    s = sents[si]
    if not m.group(2):
        return s
    cl = clauses(s)
    a = ord(m.group(2)) - 97
    b = ord(m.group(3)) - 97 if m.group(3) else a
    if not (0 <= a <= b < len(cl)):
        return None
    start = s.find(cl[a])
    end = s.find(cl[b], start) + len(cl[b])
    out = s[start:end].strip(" ,;")
    # drop a leading connective so the span starts at the clause's own words ("and mid-summer ..." -> "mid-summer ...")
    return re.sub(r"^(and|but|while|whereas|or)\s+", "", out, flags=re.I)


def word_count(s):
    s = clean(s)
    return len(re.findall(r"[A-Za-z0-9]+", s)) + len(_CJK.findall(s)) // 2


def is_cjk(s):
    return bool(_CJK.search(s or ""))


def slug(s, n=48):
    s = re.sub("[^0-9a-zA-Z\u4e00-\u9fff]+", "_", clean(s).strip().lower()).strip("_")
    return (s[:n] or "x").strip("_")
