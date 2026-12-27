# minimax-cn-guide

**国内 AI 编程工具配置指南：Antigravity / agy + Codex 接入 MiniMax 国内站**

面向中国大陆环境整理的本地配置方案：**不用 Google 账号、不用 ChatGPT 账号**，只要一个 MiniMax 国内站 API Key，就能让 Antigravity 和 Codex 用上 MiniMax 的模型。

## 包含的两套方案

| 方案 | 入口 | 原理 | 请求路径 |
| --- | --- | --- | --- |
| Antigravity / agy | [antigravity/README.md](antigravity/README.md) | 企业网关认证 + 本地 8788 协议转换代理 | 本机 8788 → https://api.minimax.cn/anthropic/v1/messages |
| Codex CLI | [codex/README.md](codex/README.md) | 自定义 model provider（Responses API） | https://api.minimax.cn/v1 |

两套方案**互相独立**，可以只配一套，也可以都配。它们共用同一把 MiniMax 国内站 API Key
（两篇教程里都示例用 ~/.config/agy-minimax/minimax.key；按自己的情况放即可）。

当前覆盖 3 个模型：

| 模型 | Antigravity 里的别名 | Codex 里的 slug |
| --- | --- | --- |
| MiniMax-M4 | minimax-m4 | MiniMax-M4 |
| MiniMax-M3.1-Flash | minimax-m3.1-flash | MiniMax-M3.1-Flash |
| DeepSeek-Flash | deepseek-flash | DeepSeek-Flash |

## 快速开始

1. 去 MiniMax 国内站控制台拿 API Key。
2. 要用 Antigravity：看 [antigravity/README.md](antigravity/README.md)
3. 要用 Codex：看 [codex/README.md](codex/README.md)

每篇教程都包含：原理、文件清单、完整配置示例、验证步骤、常见问题、加模型和回滚方法。

## 目录结构

~~~text
minimax-cn-guide/
├── README.md                         # 本文件（总览）
├── .gitignore
├── antigravity/
│   ├── README.md                     # Antigravity / agy 接入教程
│   ├── proxy.py                      # 本地协议转换代理（Gemini API → MiniMax Anthropic）
│   ├── agy-minimax                   # 代理启停脚本
│   ├── config.example.json           # 代理配置模板
│   ├── gateway-config.example.json   # ~/.gemini/config/config.json 示例
│   ├── merge-gateway-config.py       # 备份并合并 gateway + models 块
│   └── verify.py                     # 代理 / 模型列表自检
└── codex/
    ├── README.md                     # Codex CLI 接入教程
    ├── config.toml.example           # ~/.codex/config.toml 模板
    ├── custom-catalog.example.json   # ~/.codex/model-catalogs/custom-catalog.json 示例
    ├── apply-codex-config.py         # 备份并写 Codex 配置
    └── verify-codex.py               # Codex 配置自检
~~~

## 安全提示

- 本仓库里**没有任何真实 API Key、本地口令或 token**；示例里的 YOUR_MINIMAX_API_KEY 只是占位符。
- 你自己的 ~/.codex/config.toml、~/.config/agy-minimax/minimax.key、local.token 等文件是私密文件：
  权限设成 600，**绝对不要提交到 GitHub，也不要发给别人**。
- .gitignore 已经排除了 *.key、*.token、*.log、*.bak* 等常见泄露源，但提交前仍请自己检查一遍。
- Antigravity 的本地代理只监听 127.0.0.1，不要改成 0.0.0.0 暴露到网络。

## 已验证环境

- 2026-12-27，Android 的 AntiGem Linux 环境。
- agy 1.6.4（Antigravity 企业网关模式）；Codex CLI 0.180.0。
- 两个方案都实测过实际对话；不同版本或不同平台可能需要调整字段，请以对应版本文档为准。

## 免责声明

本项目是个人整理的第三方配置教程，与 Google、Antigravity、OpenAI、MiniMax 均无官方关系。
属于非官方接入方式；软件升级可能让配置失效，使用风险自己承担，并请遵守相关服务条款。

