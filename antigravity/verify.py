#!/usr/bin/env python3
"""检查 8788 代理、模型列表和 ~/.gemini/config/config.json 是否就绪。"""
import json
import pathlib
import urllib.request

HOME = pathlib.Path.home()
TOKEN = HOME / ".config" / "agy-minimax" / "local.token"


def main():
    token = TOKEN.read_text(encoding="utf-8").strip()
    health = json.loads(urllib.request.urlopen("http://127.0.0.1:8788/health", timeout=5).read())
    print("health:", health.get("status"), "| models:", health.get("models"))

    req = urllib.request.Request("http://127.0.0.1:8788/v1beta/models", headers={"x-goog-api-key": token})
    d = json.loads(urllib.request.urlopen(req, timeout=5).read())
    names = [m.get("name") for m in d.get("models", [])]
    print("proxy /v1beta/models:", names)

    cfg = json.loads((HOME / ".gemini" / "config" / "config.json").read_text(encoding="utf-8"))
    print("gateway.enabled:", cfg.get("gateway", {}).get("enabled"))
    print("config models.list:", [m.get("modelId") for m in cfg.get("models", {}).get("list", [])])
    print("OK" if len(names) >= 1 and cfg.get("gateway", {}).get("enabled") else "FAILED")


if __name__ == "__main__":
    main()
