#!/usr/bin/env python3
"""Check the submission directory against the stated limits (not part of the skill itself)."""
import os
import re
import sys

root = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
errors, files, total = [], [], 0
for d, dirs, fs in os.walk(root):
    if ".git" in dirs:
        errors.append("a .git directory inside the submission counts against the 50-file limit; keep it outside")
    dirs[:] = [x for x in dirs if x not in ("__pycache__", ".git")]
    for f in fs:
        if f in (".gitignore", ".gitattributes"):
            continue
        p = os.path.join(d, f)
        if os.path.islink(p):
            errors.append("symlink: " + p)
        if f.endswith(".pyc"):
            errors.append("compiled file: " + p)
        size = os.path.getsize(p)
        total += size
        files.append(p)
        if size > 500 * 1024:
            errors.append("over 500KB: %s (%d)" % (p, size))
        try:
            open(p, encoding="utf-8").read()
        except UnicodeDecodeError:
            errors.append("not UTF-8 text: " + p)
if len(files) > 50:
    errors.append("%d files (max 50)" % len(files))
if total > 2 * 1024 * 1024:
    errors.append("total %d bytes (max 2MB)" % total)
skill = os.path.join(root, "SKILL.md")
if not os.path.isfile(skill):
    errors.append("SKILL.md missing")
else:
    head = open(skill, encoding="utf-8").read().split("---")
    if len(head) < 3 or not re.search(r"^name:\s*\S", head[1], re.M) or not re.search(r"^description:\s*\S",
                                                                                         head[1], re.M):
        errors.append("SKILL.md frontmatter needs name and description")
gh = os.path.join(root, "GITHUB_URL.txt")
if not os.path.isfile(gh) or not open(gh, encoding="utf-8").readline().startswith("https://github.com/"):
    errors.append("GITHUB_URL.txt missing or first line is not a github.com URL")
print("files=%d total_bytes=%d" % (len(files), total))
for e in errors:
    print("ERROR", e)
print("OK" if not errors else "FAILED")
sys.exit(1 if errors else 0)
