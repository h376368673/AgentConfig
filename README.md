# 国内 AI 编程工具配置指南

**给国内客户配置 Codex 和 Antigravity（反重力）的教程**

面向中国大陆网络环境整理的本地方案：**不用 Google 账号、不用 ChatGPT 账号**，用国内可直接访问的模型服务。

> 本仓库以 MiniMax 国内站作为已经实测的示例，但**不绑定 MiniMax**。
> 只要模型服务商提供对应兼容接口，可按第 2 节的方法替换配置。

## 1. 包含的两套方案

| 方案 | 入口 | 原理 | 请求路径（当前示例） |
| --- | --- | --- | --- |
| Antigravity / agy | [antigravity/README.md](antigravity/README.md) | 企业网关认证 + 本地 8788 协议转换代理 | 本机 8788 → https://api.minimax.cn/anthropic/v1/messages |
| Codex CLI | [codex/README.md](codex/README.md) | 自定义 model provider（Responses API） | https://api.minimax.cn/v1 |

两套方案**互相独立**，可以只配一套，也可以都配。

当前 MiniMax 国内站示例覆盖 3 个模型：

| 模型 | Antigravity 里的别名 | Codex 里的 slug |
| --- | --- | --- |
| MiniMax-M4 | minimax-m4 | MiniMax-M4 |
| MiniMax-M3.1-Flash | minimax-m3.1-flash | MiniMax-M3.1-Flash |
| DeepSeek-Flash | deepseek-flash | DeepSeek-Flash |

## 2. 换成其他国内模型服务

配置思路不限于 MiniMax。当前只对 MiniMax 国内站做过实测，换别家前要自己验证。

### Codex

改 [codex/config.toml.example](codex/config.toml.example) 里的：
- base_url → 服务商的 OpenAI 兼容地址
- model → 服务商的模型 id
- model_provider / [model_providers.*] 的名字 → 自己起
- experimental_bearer_token → 服务商的 API Key
- wire_api = "responses" → 服务商必须支持 OpenAI Responses API

再改 [codex/custom-catalog.example.json](codex/custom-catalog.example.json) 里每个条目的 slug、display_name、
description、context_window 等，换成该服务商的模型信息。

### Antigravity / agy

改 [antigravity/config.example.json](antigravity/config.example.json) 里的：
- upstream_url → 服务商的 Anthropic 兼容 Messages 接口（当前 proxy 只做 Gemini API → Anthropic Messages 翻译）
- models 数组的 upstream → 服务商模型名；alias 可以自己起

如果服务商不是 Anthropic 兼容格式，需要改 antigravity/proxy.py 的翻译层。
gateway.url 仍是本机 http://127.0.0.1:8788，gateway.apiKey 仍是本地代理口令，不要改成服务商的 key。

## 3. 快速开始

1. 去你用的国内模型服务商控制台拿 API Key。
2. 要用 Antigravity：看 [antigravity/README.md](antigravity/README.md)
3. 要用 Codex：看 [codex/README.md](codex/README.md)

每篇教程都包含：原理、文件清单、完整配置示例、验证步骤、常见问题、加模型和回滚方法。

## 4. 目录结构

~~~text
cn-ai-coding-guide/
├── README.md                         # 本文件（总览）
├── .gitignore
├── antigravity/
│   ├── README.md                     # Antigravity / agy 接入教程（以 MiniMax 国内站为例）
│   ├── proxy.py                      # 本地协议转换代理（Gemini API → Anthropic Messages）
│   ├── agy-minimax                   # 代理启停脚本
│   ├── config.example.json           # 代理配置模板
│   ├── gateway-config.example.json   # ~/.gemini/config/config.json 示例
│   ├── merge-gateway-config.py       # 备份并合并 gateway + models 块
│   └── verify.py                     # 代理 / 模型列表自检
└── codex/
    ├── README.md                     # Codex CLI 接入教程（以 MiniMax 国内站为例）
    ├── config.toml.example           # ~/.codex/config.toml 模板
    ├── custom-catalog.example.json   # ~/.codex/model-catalogs/custom-catalog.json 示例
    ├── apply-codex-config.py         # 备份并写 Codex 配置
    └── verify-codex.py               # Codex 配置自检
~~~

## 5. 安全提示

- 本仓库里**没有任何真实 API Key、本地口令或 token**；示例里的占位符都要换成你自己的。
- 你自己的 ~/.codex/config.toml、~/.config/agy-minimax/minimax.key、local.token 等文件是私密文件：
  权限设成 600，**绝对不要提交到 GitHub，也不要发给别人**。
- .gitignore 已经排除了 *.key、*.token、*.log、*.bak* 等常见泄露源，但提交前仍请自己检查一遍。
- Antigravity 的本地代理只监听 127.0.0.1，不要改成 0.0.0.0 暴露到网络。

## 6. 已验证环境

- 2026-12-27，Android 的 AntiGem Linux 环境。
- agy 1.6.4（Antigravity 企业网关模式）；Codex CLI 0.180.0。
- 两个方案都实测过实际对话（示例均为 MiniMax 国内站）；其他服务商尚未验证。

## 7. 免责声明

本项目是个人整理的第三方配置教程，与各模型服务商及工具官方均无官方关系。
属于非官方接入方式；软件升级可能让配置失效，使用风险自己承担，并请遵守相关服务条款。

