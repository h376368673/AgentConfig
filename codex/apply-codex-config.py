#!/usr/bin/env python3
"""一键写 Codex 的 MiniMax 配置（会先备份旧的 config.toml 和 catalog）。

用法：
  python3 apply-codex-config.py
  python3 apply-codex-config.py --key-file /path/to/minimax.key

默认从 ~/.config/agy-minimax/minimax.key 读 MiniMax 国内站 API Key。
注意：这个脚本会覆盖 ~/.codex/config.toml（旧文件会先备份）；若你原来有别的 Codex 设置，请手动合并。
"""
import argparse
import json
import os
import pathlib
import shutil
import time

HOME = pathlib.Path.home()
GUIDE = pathlib.Path(__file__).resolve().parent
CFG_DIR = HOME / ".codex"
CFG = CFG_DIR / "config.toml"
CAT_DIR = CFG_DIR / "model-catalogs"
CAT = CAT_DIR / "custom-catalog.json"
BACKUP_DIR = HOME / ".local" / "state" / "agy-minimax" / "backups"


def backup(path: pathlib.Path, suffix: str) -> None:
    if path.exists():
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        bak = BACKUP_DIR / (path.name + ".before." + suffix)
        shutil.copyfile(path, bak)
        os.chmod(bak, 0o600)
        print("已备份:", bak)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key-file", default=str(HOME / ".config/agy-minimax/minimax.key"))
    args = ap.parse_args()

    key_path = pathlib.Path(args.key_file).expanduser()
    if not key_path.exists():
        raise SystemExit("找不到 API Key 文件: %s；请先准备，或用 --key-file 指定" % key_path)
    key = key_path.read_text(encoding="utf-8").strip()
    if not key:
        raise SystemExit("API Key 文件是空的: %s" % key_path)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup(CFG, stamp + ".toml")
    backup(CAT, stamp + ".json")

    CFG_DIR.mkdir(parents=True, exist_ok=True)
    text = """model = "MiniMax-M4"
model_provider = "minimax"
model_context_window = 524288
model_catalog_json = "~/.codex/model-catalogs/custom-catalog.json"
forced_login_method = "api"

[model_providers.minimax]
name = "MiniMax"
base_url = "https://api.minimax.cn/v1"
experimental_bearer_token = %s
wire_api = "responses"
""" % json.dumps(key)
    CFG.write_text(text, encoding="utf-8")
    os.chmod(CFG, 0o600)

    CAT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(GUIDE / "custom-catalog.example.json", CAT)
    os.chmod(CAT, 0o600)
    print("已写入:", CFG)
    print("已写入:", CAT)
    print("接下来重启 Codex 后台服务（或重开 Codex），再跑 codex doctor / codex exec 验证。")


if __name__ == "__main__":
    main()
