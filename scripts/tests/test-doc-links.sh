#!/usr/bin/env bash
# Memastikan tautan relatif (berkas dan #anchor) di README.md, CHANGELOG.md, dan docs/*.md valid, dan tidak ada tanda pisah panjang.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$here"
python3 - <<'PY'
import os, re, sys, glob
files = ["README.md", "CHANGELOG.md"] + sorted(glob.glob("docs/*.md")) + ["branding/README.md", "config/dms/README.md"]
files = [f for f in files if os.path.exists(f)]

def slug(h):
    h = re.sub(r"`", "", h.strip().lower())
    h = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", h)
    h = re.sub(r"[^\w\- ]", "", h, flags=re.UNICODE)
    return h.replace(" ", "-")

def anchors(path):
    out, seen, fence = set(), {}, False
    for line in open(path, encoding="utf-8"):
        if line.lstrip().startswith("```"):
            fence = not fence
        if fence:
            continue
        m = re.match(r"#{1,6}\s+(.*)", line)
        if m:
            s = slug(m.group(1)); n = seen.get(s, 0); seen[s] = n + 1
            out.add(s if n == 0 else "%s-%d" % (s, n))
        for a in re.findall(r'id="([^"]+)"', line):
            out.add(a)
    return out

bad = []
for f in files:
    text = open(f, encoding="utf-8").read()
    if "\u2014" in text:
        bad.append("%s: mengandung tanda pisah panjang" % f)
    plain = re.sub(r"```.*?```", "", text, flags=re.S)
    plain = re.sub(r"`[^`\n]*`", "", plain)
    for target in re.findall(r"\]\(([^)\s]+)\)", plain):
        if re.match(r"[a-z]+:", target):
            continue
        p, _, frag = target.partition("#")
        dest = os.path.normpath(os.path.join(os.path.dirname(f), p)) if p else f
        if not os.path.exists(dest):
            bad.append("%s: berkas tidak ada: %s" % (f, target)); continue
        if frag and dest.endswith(".md") and frag not in anchors(dest):
            bad.append("%s: anchor tidak ada: %s" % (f, target))
if bad:
    print("\n".join(bad)); sys.exit(1)
print("OK tautan dokumen:", len(files), "berkas")
PY
