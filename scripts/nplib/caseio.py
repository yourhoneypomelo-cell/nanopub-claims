"""Read /input/case.json + task.md, find the materials, and understand the output contract.

The fixed cases are not public, so nothing here assumes a particular case layout. Materials are found by
(1) string values in case.json that name an existing file, (2) inline text fields, and (3) any other file
in the input directory. The output contract may be a list of names, a dict of name -> description/type, or a
JSON Schema; ``contract_fields`` normalises all three.
"""
import json
import os
import re

from . import extract

SKIP_FILES = {"case.json", "task.md", "key.json"}
INLINE_KEYS = ("text", "paragraph", "paragraphs", "passage", "excerpt", "content", "abstract", "body",
               "material_text", "source_text", "full_text", "fulltext", "statement", "claim_text", "conclusion")
MATERIAL_EXT = extract.PDF_EXT | extract.TEXT_EXT | extract.MARKUP_EXT | extract.IMAGE_EXT | {".json"}


def read_json(path):
    with open(path, "rb") as f:
        raw = f.read().decode("utf-8-sig", "replace")
    return json.loads(raw)


def load_case(input_dir):
    case_path = os.path.join(input_dir, "case.json")
    task_path = None
    for cand in (os.path.join(input_dir, "task.md"), os.path.join(os.getcwd(), "task.md"), "/app/task.md",
                 "/task.md"):
        if os.path.isfile(cand):
            task_path = cand
            break
    case, err = {}, None
    if os.path.isfile(case_path):
        try:
            case = read_json(case_path)
        except Exception as e:
            err = "case.json is not valid JSON: %s" % e
    else:
        err = "case.json not found in %s" % input_dir
    task = ""
    if task_path:
        with open(task_path, "rb") as f:
            task = f.read().decode("utf-8", "replace")
    return case, task, case_path, task_path, err


def case_id(case, input_dir):
    for k in ("case_id", "caseId", "id", "case", "name"):
        v = case.get(k) if isinstance(case, dict) else None
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v)
    return os.path.basename(os.path.abspath(input_dir)) or "case"


def _walk(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk(v, path + "/" + str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk(v, path + "[%d]" % i)
    else:
        yield path, obj


def _resolve(value, input_dir, case_dir):
    v = value.strip()
    if not v or len(v) > 400 or "\n" in v:
        return None
    cands = [os.path.join(input_dir, v), os.path.join(case_dir, v), os.path.join(input_dir, os.path.basename(v))]
    if os.path.isabs(v):
        cands.insert(0, v)
    if v.startswith("/input/"):
        cands.append(os.path.join(input_dir, v[len("/input/"):]))
    for c in cands:
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


def find_materials(case, input_dir, case_path):
    """Return a list of material dicts: {source_id, kind: file|inline, path|text, case_pointer, entry}."""
    found, seen = [], set()
    case_dir = os.path.dirname(os.path.abspath(case_path)) if case_path else input_dir
    for ptr, val in _walk(case):
        if isinstance(val, str):
            p = _resolve(val, input_dir, case_dir)
            if p and os.path.splitext(p)[1].lower() in MATERIAL_EXT and os.path.basename(p) not in SKIP_FILES:
                if p not in seen:
                    seen.add(p)
                    found.append({"kind": "file", "path": p, "case_pointer": ptr})
    # inline texts (only long ones, to avoid picking up titles or instructions)
    for ptr, val in _walk(case):
        key = re.split(r"[/\[]", ptr.strip("/"))[-1].lower() if ptr else ""
        if isinstance(val, str) and ((len(val) >= 60 and key in INLINE_KEYS) or len(val) >= 1500):
            if not re.search(r"(instruction|requirement|rubric|contract|task|prompt|question|assertion|claim|"
                             r"statement|hypothes|verif|check|answer|query|item)", ptr, re.I):
                found.append({"kind": "inline", "text": val, "case_pointer": ptr})
    # every other file in the input tree
    for root, dirs, files in os.walk(input_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for fn in sorted(files):
            p = os.path.abspath(os.path.join(root, fn))
            if fn in SKIP_FILES or p in seen or fn.startswith("."):
                continue
            if os.path.splitext(fn)[1].lower() in MATERIAL_EXT:
                seen.add(p)
                found.append({"kind": "file", "path": p, "case_pointer": None})
    # JSON files are only materials if they hold text; a JSON material is flattened into text later
    for i, m in enumerate(found, 1):
        m["source_id"] = "S%d" % i
    return found


def entry_for(case, pointer):
    """The dict in case.json that holds a material reference (often carries title/doi of that material)."""
    if not pointer or not isinstance(case, dict):
        return None
    parts = re.findall(r"/([^/\[]+)|\[(\d+)\]", pointer)
    node, parent = case, None
    for key, idx in parts:
        parent = node
        try:
            node = node[int(idx)] if idx else node[key]
        except Exception:
            return None
    return parent if isinstance(parent, dict) else None


def json_material_to_text(path):
    data = read_json(path)
    lines = []
    for ptr, val in _walk(data):
        if isinstance(val, str) and len(val.strip()) > 0:
            lines.append(val.strip())
    return "\n\n".join(lines)


# ---------------------------------------------------------------- output contract

def find_contract(case):
    if not isinstance(case, dict):
        return None
    for k in ("output_contract", "outputContract", "output_schema", "output", "outputs", "deliverables",
              "expected_output", "expected_outputs", "result_contract"):
        if k in case and case[k]:
            return case[k]
    for k, v in case.items():
        if isinstance(v, dict):
            r = find_contract(v)
            if r:
                return r
    return None


def contract_fields(contract):
    """Return an ordered list of {name, description, type, required, items} from any contract shape."""
    out = []
    if contract is None:
        return out
    if isinstance(contract, str):
        for name in re.findall(r"[`\"']?([A-Za-z_][A-Za-z0-9_]{1,60})[`\"']?\s*[:：]", contract):
            out.append({"name": name, "description": None, "type": None, "required": True})
        return out
    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                out.append({"name": item, "description": None, "type": None, "required": True})
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key") or item.get("id")
                if name:
                    out.append({"name": str(name), "description": item.get("description") or item.get("desc"),
                                "type": item.get("type"), "required": item.get("required", True),
                                "items": item.get("items") or item.get("fields") or item.get("schema")})
        return out
    if isinstance(contract, dict):
        if "properties" in contract and isinstance(contract["properties"], dict):
            req = set(contract.get("required") or [])
            for name, spec in contract["properties"].items():
                spec = spec if isinstance(spec, dict) else {"description": spec}
                out.append({"name": name, "description": spec.get("description"), "type": spec.get("type"),
                            "required": name in req or not req, "items": spec.get("items") or spec.get("properties")})
            return out
        if "fields" in contract or "required_fields" in contract:
            return contract_fields(contract.get("fields") or contract.get("required_fields"))
        for name, spec in contract.items():
            if isinstance(spec, dict):
                out.append({"name": name, "description": spec.get("description") or spec.get("desc"),
                            "type": spec.get("type"), "required": spec.get("required", True),
                            "items": spec.get("items") or spec.get("fields") or spec.get("properties")})
            elif isinstance(spec, list):
                out.append({"name": name, "description": None, "type": "array", "required": True,
                            "items": spec[0] if spec else None})
            else:
                out.append({"name": name, "description": spec if isinstance(spec, str) else None,
                            "type": None, "required": True})
    return out


def item_keys(items):
    """Sub-field names an array field expects for each element, if the contract says."""
    if isinstance(items, dict):
        if "properties" in items and isinstance(items["properties"], dict):
            return list(items["properties"].keys())
        return [k for k in items.keys() if k not in ("type", "description", "required")]
    if isinstance(items, list):
        keys = []
        for x in items:
            if isinstance(x, str):
                keys.append(x)
            elif isinstance(x, dict) and (x.get("name") or x.get("field")):
                keys.append(x.get("name") or x.get("field"))
        return keys
    return []


ITEM_KEYS = re.compile(r"(question|queries|query|assertions?|claims?|statements?|hypothes|to_check|to_verify|"
                       r"verify|checks?|items|problems|prompts)", re.I)


def task_items(case):
    """Questions / assertions-to-verify the case lists, as [{item_id, kind, text, raw}] (kind: question|assertion)."""
    out = []
    if not isinstance(case, dict):
        return out

    def visit(obj, key, depth):
        if depth > 4:
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("output_contract", "outputContract", "output_schema"):
                    continue
                visit(v, k, depth + 1)
        elif isinstance(obj, list) and key and ITEM_KEYS.search(key):
            kind = "question" if re.search(r"(question|quer|prompt|problem)", key, re.I) else "assertion"
            for i, it in enumerate(obj, 1):
                if isinstance(it, str):
                    text, iid = it, None
                elif isinstance(it, dict):
                    text = next((it[k] for k in ("question", "text", "assertion", "claim", "statement", "query",
                                                 "content", "prompt") if isinstance(it.get(k), str)), None)
                    iid = it.get("id") or it.get("question_id") or it.get("assertion_id") or it.get("claim_id")
                else:
                    continue
                if text:
                    k2 = kind if not (isinstance(text, str) and text.rstrip().endswith("?")) else "question"
                    out.append({"item_id": str(iid or ("%s%d" % ("Q" if k2 == "question" else "A", i))),
                                "kind": k2, "text": text, "raw": it, "case_key": key})
    visit(case, None, 0)
    return out
