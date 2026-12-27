#!/usr/bin/env python3
"""把 agy 企业网关 + 模型列表安全合并进 ~/.gemini/config/config.json。

只改 gateway 和 models 两个顶层键，其它字段（plugins、userSettings 等）原样保留。
改前会把原文件备份到 ~/.local/state/agy-minimax/backups/config.before-gateway.<时间>.json。
"""
import json
import os
import pathlib
import shutil
import time

HOME = pathlib.Path.home()
CFG = HOME / ".gemini" / "config" / "config.json"
TOKEN = HOME / ".config" / "agy-minimax" / "local.token"
BACKUP_DIR = HOME / ".local" / "state" / "agy-minimax" / "backups"

MODELS = [
    {"modelId": "minimax-m4", "displayName": "MiniMax M4",
     "maxTokens": 1000000, "maxOutputTokens": 65535, "supportsImages": False},
    {"modelId": "minimax-m3.1-flash", "displayName": "MiniMax M3.1 Flash",
     "maxTokens": 1000000, "maxOutputTokens": 65535, "supportsImages": False},
    {"modelId": "deepseek-flash", "displayName": "DeepSeek Flash",
     "maxTokens": 1000000, "maxOutputTokens": 65535, "supportsImages": False},
]


def main():
    if not TOKEN.exists():
        raise SystemExit("缺少本地代理口令: %s（先按教程第 2 步生成）" % TOKEN)
    token = TOKEN.read_text(encoding="utf-8").strip()
    if not token:
        raise SystemExit("本地代理口令为空: %s" % TOKEN)

    data = {}
    if CFG.exists():
        text = CFG.read_text(encoding="utf-8").strip()
        data = json.loads(text) if text else {}
        if not isinstance(data, dict):
            raise SystemExit("原 config.json 不是 JSON 对象，先检查: %s" % CFG)
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        bak = BACKUP_DIR / ("config.before-gateway." + time.strftime("%Y%m%d-%H%M%S") + ".json")
        shutil.copyfile(CFG, bak)
        os.chmod(bak, 0o600)
        print("已备份原配置:", bak)

    data["gateway"] = {
        "enabled": True,
        "url": "http://127.0.0.1:8788",
        "wireProtocol": "genai",
        "apiKey": token,
    }

    models = data.get("models")
    if not isinstance(models, dict):
        models = {}
    models.setdefault("defaultModelId", "minimax-m4")
    items = models.get("list")
    if not isinstance(items, list):
        items = []
    by_id = {m.get("modelId"): m for m in items if isinstance(m, dict)}
    for spec in MODELS:
        if spec["modelId"] not in by_id:
            items.append(spec)
    models["list"] = items
    data["models"] = models

    CFG.parent.mkdir(parents=True, exist_ok=True)
    CFG.write_text(json.dumps(data, ensure_ascii=False, indent=2) + chr(10), encoding="utf-8")
    os.chmod(CFG, 0o600)
    print("已写入:", CFG)
    print("gateway.url=http://127.0.0.1:8788, models.list 含 %d 个模型" % len(items))


if __name__ == "__main__":
    main()
