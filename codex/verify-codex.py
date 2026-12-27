#!/usr/bin/env python3
"""检查 Codex 的 MiniMax 配置文件是否就位（不联网）。"""
import json
import pathlib

HOME = pathlib.Path.home()
CFG = HOME / ".codex" / "config.toml"
CAT = HOME / ".codex" / "model-catalogs" / "custom-catalog.json"

text = CFG.read_text(encoding="utf-8") if CFG.exists() else ""
data = json.loads(CAT.read_text(encoding="utf-8")) if CAT.exists() else {}
slugs = [m.get("slug") for m in data.get("models", [])]

checks = [
    ("config.toml exists", CFG.exists()),
    ("model_provider = minimax", 'model_provider = "minimax"' in text),
    ("wire_api = responses", 'wire_api = "responses"' in text),
    ("forced_login_method = api", 'forced_login_method = "api"' in text),
    ("custom-catalog exists", CAT.exists()),
    ("catalog models", slugs),
]
for name, value in checks:
    print(("OK" if (value if not isinstance(value, list) else len(value) == 3) else "FAIL"), name, ":", value)
print("OK" if all(v if not isinstance(v, list) else len(v) == 3 for _, v in checks) else "FAILED")
