# Codex 接入 MiniMax 教程

> 本文件是 cn-ai-coding-guide 项目的 Codex 分册，总览见 [../README.md](../README.md)。

这份教程记录的是 **2026-12-27 在这台 Android 的 AntiGem 环境里实测通过的做法**（Codex CLI 0.180.0）。
换新手机可以照着重做，电脑上的配置基本一样。

相关教程：[../antigravity/README.md](../antigravity/README.md) 是 Antigravity 的 8788 网关那一套，两者互相独立。

目标：**不用 ChatGPT / OpenAI 账号登录**，让 Codex 直接用 MiniMax 国内站的模型。

---

## 1. 原理

Codex 支持“自定义模型提供商”。把默认 provider 指向 MiniMax，并告诉 Codex 不需要 OpenAI 登录即可：

~~~text
Codex CLI / AntiGem 的 Codex 页面
          │  OpenAI Responses API
          ▼
  https://api.minimax.cn/v1
   → MiniMax-M4 / MiniMax-M3.1-Flash / DeepSeek-Flash
~~~

关键设置都在 ~/.codex/config.toml：

- model_provider = "minimax" → 使用下面定义的 [model_providers.minimax]
- base_url = "https://api.minimax.cn/v1" → MiniMax 国内站
- wire_api = "responses" → 用 OpenAI Responses 协议
- experimental_bearer_token = MiniMax 的 API Key → 带在请求里的认证
- forced_login_method = "api" → 不再要 ChatGPT 登录
- model_catalog_json = ... → 告诉 Codex 各个模型的名称、上下文和推理档位

注意：**Codex 这条路直接连接 api.minimax.cn，不经过 Antigravity 的 8788 本地代理**，
和 8788 有没有在跑没关系。两套方案用的都是同一把 MiniMax 国内站 API Key。

当前配置的 3 个模型：

| 模型 slug（代码/命令里用） | 显示名 | 默认推理档位 |
| --- | --- | --- |
| MiniMax-M4 | MiniMax-M4 | max |
| MiniMax-M3.1-Flash | MiniMax-M3.1-Flash | medium |
| DeepSeek-Flash | DeepSeek-Flash | medium |

---

## 2. 文件清单

| 文件 | 作用 | 权限 |
| --- | --- | --- |
| ~/.codex/config.toml | Codex 主配置：默认模型、provider、base_url、API Key | 600 |
| ~/.codex/model-catalogs/custom-catalog.json | 模型元数据（模型选择器、推理档位都在这里） | 600 |
| ~/.codex/model-catalogs/custom-catalog.json.bak.* | 旧版模型文件的备份 | — |

这个教程文件夹里带的东西：

- config.toml.example —— Codex 主配置模板（API Key 要换成自己的）
- custom-catalog.example.json —— 当前 3 个模型的完整 model catalog，可直接复制
- apply-codex-config.py —— 自动备份并写配置 / 复制 catalog 的小脚本
- verify-codex.py —— 检查配置文件和模型列表是否就位的脚本

---

## 3. 开始之前

确认两件事：

1. Codex CLI 可用：运行 codex --version，本机是 0.180.0。
2. 有 MiniMax 国内站的 API Key。按上面的 AntiGem 教程，它一般存在
   ~/.config/agy-minimax/minimax.key。也可用下面的命令试一下（不会打印 key）：

~~~sh
curl -s https://api.minimax.cn/v1/models \
  -H "Authorization: Bearer $(cat ~/.config/agy-minimax/minimax.key)" | head -c 300
~~~

返回里有 data 和一堆 id（MiniMax-M4、MiniMax-M3.1-Flash、DeepSeek-Flash 等）就说明 key 可用。
**模型名必须和接口 id 完全一致（大小写一致）**。

---

## 4. 安装步骤

下面的 $GUIDE 指本仓库的 codex/ 文件夹路径，换成你机器上的实际路径。

### 第 1 步：写 ~/.codex/config.toml

用教程里的 config.toml.example（复制后把 YOUR_MINIMAX_API_KEY 换成你的真 key）：

~~~sh
mkdir -p ~/.codex ~/.codex/model-catalogs
cp "$GUIDE/config.toml.example" ~/.codex/config.toml
chmod 600 ~/.codex/config.toml
~~~

文件内容：

~~~toml
model = "MiniMax-M4"
model_provider = "minimax"
model_context_window = 524288
model_catalog_json = "~/.codex/model-catalogs/custom-catalog.json"
forced_login_method = "api"

[model_providers.minimax]
name = "MiniMax"
base_url = "https://api.minimax.cn/v1"
experimental_bearer_token = "YOUR_MINIMAX_API_KEY"
wire_api = "responses"
~~~

各字段意思：

- model：默认模型，写 MiniMax-M4（也可以改成另外两个之一）
- model_provider：必须等于下面 [model_providers.minimax] 的名字
- model_context_window：上下文窗口，我们这里用 524288（512K）
- model_catalog_json：模型元数据文件路径，用 ~ 开头 Codex 能展开
- forced_login_method = "api"：跳过 ChatGPT 登录的关键
- name：提供商显示名，随便起，但要配置里引用同一名字
- base_url：MiniMax 国内站的 OpenAI 兼容地址 https://api.minimax.cn/v1
- experimental_bearer_token：MiniMax 的 API Key（这个文件是 600 权限，别外传）
- wire_api = "responses"：必须用 Responses API

### 第 2 步：写模型元数据 ~/.codex/model-catalogs/custom-catalog.json

~~~sh
cp "$GUIDE/custom-catalog.example.json" ~/.codex/model-catalogs/custom-catalog.json
chmod 600 ~/.codex/model-catalogs/custom-catalog.json
~~~

这个文件包含 3 个模型的完整条目：MiniMax-M4、MiniMax-M3.1-Flash、DeepSeek-Flash。
每个条目的关键字段：

- slug：模型 ID，必须和 codex --model ... / config.toml 的 model 完全一致
- display_name：界面显示的名字
- context_window / max_context_window：524288
- supported_reasoning_levels：low / medium / high / xhigh / max
- default_reasoning_level：M4 用 max，另外两个用 medium

没有这个文件，在 Codex 里指定其他模型会提示「缺少模型元数据」并用回退参数；
有了它，模型选择列表里能看到这 3 个模型，也可以选各自的推理档位。

### 第 3 步（可选）：用脚本一键生成

如果不想手动改，可以直接跑教程带的脚本（它会先备份旧文件）：

~~~sh
python3 "$GUIDE/apply-codex-config.py"
~~~

它默认读 ~/.config/agy-minimax/minimax.key 作为 API Key；
如果 key 在别处，加上 --key-file /你的路径/minimax.key。

注意：这个脚本会覆盖 ~/.codex/config.toml，只在没有别的 Codex 定制配置时直接用；
你原来如果改过别的 Codex 设置，请手动合并，不要直接覆盖。

### 第 4 步：让 Codex 重新读配置

- **电脑上**：新开一个终端跑 codex 就行（或者退出再进）。
- **Android 的 AntiGem 上**：正在跑的 Codex 后台服务还拿着旧配置，要让 **Codex app-server** 重启。
  先找到它的 PID（父进程是 agy_ide_bridge）：

~~~sh
ps -eo pid,ppid,args | grep 'codex app-server' | grep -v grep
kill -TERM <上面看到的 PID>
~~~

  等几秒，bridge 会自动把它拉起来。**只重启 codex app-server，不要动 bridge、Antigravity hub、OpenCode。**
  重启后退出 AntiGem 的 Codex 页面再进一次，模型选择里可以看到新的 3 个模型。

---

## 5. 验证

~~~sh
codex --version
# 应是 0.180.0

codex doctor | grep -E 'OpenAI auth|model|wire API'
# 应看到：OpenAI auth is not required for the active model provider
#         model   MiniMax-M4 · minimax
#         wire API responses

codex exec --skip-git-repo-check --model MiniMax-M3.1-Flash '请只回复：成功'
codex exec --skip-git-repo-check --model DeepSeek-Flash '请只回复：成功'
~~~

返回「成功」就通了。不带 --model 运行时用的是 config.toml 的默认模型 MiniMax-M4。
输出顶部还会显示 model: MiniMax-M3.1-Flash / provider: minimax，能确认没走错 provider。

（可选）AntiGem bridge 的 Codex 模型列表里应该能看到这 3 个模型：
MiniMax-M4、MiniMax-M3.1-Flash、DeepSeek-Flash。

---

## 6. 常见问题

| 现象 | 原因 / 处理 |
| --- | --- |
| 还要求登录 ChatGPT | 检查 forced_login_method = "api" 是否写了，model_provider 是否 = minimax；改完要重启 Codex app-server。 |
| 报 unrecognized setting: preferred_auth_method | 这是 MiniMax 某些文档里的值，Codex 0.180.0 不认，删掉这一行。 |
| 提示「缺少模型元数据」 | 没有配置 model_catalog_json，或 custom-catalog.json 里没有对应 slug。复制 3 个模型对应的条目。 |
| 401 / 403 未授权 | MiniMax 的 API Key 不对、过期，或不是国内站的 key。先用第 3 节的 curl 测一下。 |
| 404 / model not found | 模型名写错了（大小写要一致）。正确：MiniMax-M4、MiniMax-M3.1-Flash、DeepSeek-Flash。 |
| 改了配置没变化 | Codex app-server 缓存了旧配置。按第 4 步重启 codex app-server，或新开终端。 |
| 报 wire_api 相关错误 | wire_api 必须是 "responses"，base_url 必须是 https://api.minimax.cn/v1。 |
| 上下文超了 | model_context_window / max_context_window 是 524288。别写成超过实际模型支持的值。 |

安全提醒：~/.codex/config.toml 里有 API Key，600 权限，别发给别人；
不要把它和 Antigravity 的 ~/.gemini/config/config.json 搞混，它们是两套独立的配置。

---

## 7. 以后想添加或切换模型

1. 看平台模型列表（第 3 节那条 curl），拿到准确 id。
2. 在 ~/.codex/model-catalogs/custom-catalog.json 的 models 数组里加一个对象：
   slug = 平台 id；display_name = 想显示的名字；context_window / max_context_window = 524288；
   supported_reasoning_levels 照抄另外三个模型的一份；priority 是排序号。
3. 想在 Codex 里默认用哪个，就把 ~/.codex/config.toml 的 model 改成它的 slug。
   或者临时切：codex --model <slug> ...
4. 改完按第 4 步让 Codex app-server 重新读配置。
5. 用 codex exec --skip-git-repo-check --model <slug> '请只回复：成功' 验证。

---

## 8. 回滚

- 恢复旧配置：把 ~/.codex/config.toml 换成你的备份（本机旧版 custom-catalog 的备份在
  ~/.codex/model-catalogs/custom-catalog.json.bak.20261227144909 和 .bak.20261227145037）。
- 用 apply-codex-config.py 跑过的话，它会在
  ~/.local/state/agy-minimax/backups/ 生成 config.toml.before.<时间>.toml 和 custom-catalog.json.before.<时间>.json。
- 停用这一套：把 ~/.codex/config.toml 里 model_provider 改回原来值，或删除这个文件；
  然后重启 codex app-server（电脑上重新开 codex 即可）。

---

## 9. 注意和限制

- 这是把 Codex 的 OpenAI 兼容客户端指向 MiniMax 的 Responses API，属于非官方组合；Codex 升级
  可能导致字段名或行为变化。升级后先跑 codex doctor 和一次 codex exec 验证。
- 本机验证版本：codex-cli 0.180.0。
- 不要照抄网上带 preferred_auth_method 的配置，0.180.0 会报 unrecognized setting。
- 这套 Codex 配置和 Antigravity 的 gateway + 8788 代理是独立的两套；不要让它们互相依赖。

