#!/usr/bin/env python
"""Read _APP_VERSION from Ami.py and patch version_info.txt in-place."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
AMI_PY       = HERE / "AutoID.py"
VERSION_INFO = HERE / "version_info.txt"

# ── Read version from Ami.py ────────────────────────────────────────────────
m = re.search(r'^_APP_VERSION\s*=\s*["\']([^"\']+)["\']', AMI_PY.read_text(encoding="utf-8"), re.MULTILINE)
if not m:
    sys.exit("ERROR: _APP_VERSION not found in AutoID.py")

ver_str = m.group(1)          # e.g. "1.2.3"
parts   = ver_str.split(".")
while len(parts) < 4:
    parts.append("0")
parts = parts[:4]

try:
    tup = tuple(int(x) for x in parts)
except ValueError:
    sys.exit(f"ERROR: non-numeric version parts in '{ver_str}'")

tup_str    = f"({tup[0]}, {tup[1]}, {tup[2]}, {tup[3]})"  # (1, 2, 3, 0)
ver_dotted = ".".join(str(x) for x in tup)                  # 1.2.3.0

print(f"Version: {ver_str}  →  {tup_str}  /  {ver_dotted}")

# ── Patch version_info.txt ──────────────────────────────────────────────────
text = VERSION_INFO.read_text(encoding="utf-8")

text = re.sub(r'filevers\s*=\s*\([^)]+\)',  f"filevers={tup_str}",   text)
text = re.sub(r'prodvers\s*=\s*\([^)]+\)',  f"prodvers={tup_str}",   text)
text = re.sub(r"(u'FileVersion',\s*u')[^']*(')",
              lambda mo: mo.group(1) + ver_dotted + mo.group(2), text)
text = re.sub(r"(u'ProductVersion',\s*u')[^']*(')",
              lambda mo: mo.group(1) + ver_dotted + mo.group(2), text)

VERSION_INFO.write_text(text, encoding="utf-8")
print(f"Patched: {VERSION_INFO}")
