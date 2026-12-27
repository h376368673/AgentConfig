# 反重力（Antigravity / agy）接入 MiniMax 教程

> 本文件是 cn-ai-coding-guide 项目的 Antigravity 分册，总览见 [../README.md](../README.md)。

这份教程记录的是 **2026-12-27 在这台 Android 的 AntiGem 环境里实测通过的做法**（agy 1.6.4）。
换新手机可以照着重做；在电脑上也是同一个思路，只是“怎么让代理跟着开机”按电脑的方式设置。

目标：**不用 Google 账号登录**，让 Antigravity / agy 用本机的 8788 代理，实际调用 MiniMax 国内站的模型。

---

## 1. 原理

~~~text
Antigravity 页面 / agy 命令行
          │   Gemini API 格式请求
          ▼
  http://127.0.0.1:8788  （agy-minimax-proxy，本地 Python 代理）
          │   MiniMax Anthropic 兼容接口
          ▼
  https://api.minimax.cn/anthropic/v1/messages
   → MiniMax-M4 / MiniMax-M3.1-Flash / DeepSeek-Flash
~~~

关键有三块：

1. **网关认证**：在 ~/.gemini/config/config.json 写 gateway 块（enabled / url / wireProtocol / apiKey），agy 会走「企业网关认证」，不再需要 Google 登录态。
2. **模型列表**：同一个 config.json 的 models.list 决定 Antigravity 页面能看到哪些模型。没有它，页面会显示「0 个模型」。
3. **协议转换**：8788 的 agy-minimax-proxy 把 Gemini API 格式的请求，翻译成 MiniMax 国内的 Anthropic 格式，并按模型名把请求送到对应的上游模型。

当前配置的 3 个模型：

| 模型 ID（页面/配置里用） | 上游模型（MiniMax 平台名） | 显示名 |
| --- | --- | --- |
| minimax-m4 | MiniMax-M4 | MiniMax M4 |
| minimax-m3.1-flash | MiniMax-M3.1-Flash | MiniMax M3.1 Flash |
| deepseek-flash | DeepSeek-Flash | DeepSeek Flash |

---

## 2. 文件清单

下面的路径里的 ~ 就是当前用户的主目录。

| 文件 | 作用 | 权限 |
| --- | --- | --- |
| ~/.config/agy-minimax/minimax.key | MiniMax 国内站 API Key，只放这里 | 600 |
| ~/.config/agy-minimax/local.token | 本地代理口令（随机生成），网关和代理之间用 | 600 |
| ~/.config/agy-minimax/config.json | 代理配置：监听端口、模型映射（alias → upstream） | 600 |
| ~/.local/share/agy-minimax-proxy/proxy.py | 本地转换代理（Python 标准库，不用 pip 装包） | 755 |
| ~/.local/bin/agy-minimax | 启停脚本：start / stop / restart / status / logs / run | 755 |
| ~/.gemini/config/config.json | agy 的共享配置：gateway 块 + models.list（要合并，不能覆盖） | 600 |
| ~/.local/state/agy-minimax/proxy.log | 代理日志（不会记密钥和对话正文） | 600 |

Android 的 AntiGem 内置终端里，~ 大致是 /data/user/0/ai.antigem/files/home。电脑上就是普通的用户主目录（Windows 是 %USERPROFILE%）。

这个教程文件夹里也带了可以直接复制的文件：
- proxy.py —— 当前在用的多模型版代理
- agy-minimax —— 管理脚本
- config.example.json —— 代理配置的例子
- gateway-config.example.json —— ~/.gemini/config/config.json 的样子
- merge-gateway-config.py —— 把 gateway / models 安全合并进现有 config.json 的小脚本
- verify.py —— 跑了可以检查代理和模型列表是否正常的脚本

---

## 3. 开始之前：先确认 MiniMax 账号能用的模型

先在终端里运行（key 用你自己的，不要把 key 发进聊天）：

~~~sh
curl -s https://api.minimax.cn/anthropic/v1/models \
  -H "Authorization: Bearer $(cat ~/.config/agy-minimax/minimax.key)"
~~~

返回的 data 里会列出 id。当前这个账号能看到：DeepSeek-Flash、MiniMax-M4、MiniMax-M3.1-Flash、MiniMax-M3 等。
**模型名必须和接口返回的 id 完全一致（大小写也要一致）**。例如有人把模型写成 MiniMax-M4[1m] 会报未知模型，正确的是 MiniMax-M4。

---

## 4. 安装步骤

下面的操作，新手机上都在 AntiGem 自带的 Linux 终端里做；电脑上就在自己的 shell 里做。

### 第 1 步：创建目录、放文件

~~~sh
GUIDE=/path/to/cn-ai-coding-guide/antigravity   # 改成这个 antigravity 文件夹的路径

mkdir -p ~/.config/agy-minimax ~/.local/share/agy-minimax-proxy ~/.local/bin ~/.local/state/agy-minimax
chmod 700 ~/.config/agy-minimax ~/.local/state/agy-minimax ~/.local/share/agy-minimax-proxy

cp "$GUIDE/proxy.py" ~/.local/share/agy-minimax-proxy/proxy.py
cp "$GUIDE/agy-minimax" ~/.local/bin/agy-minimax
chmod 755 ~/.local/share/agy-minimax-proxy/proxy.py ~/.local/bin/agy-minimax
~~~

### 第 2 步：放两把“钥匙”

~~~sh
# 你的 MiniMax 国内站 API Key（一行，不要有空格）
printf '%s' '你的MiniMax密钥' > ~/.config/agy-minimax/minimax.key

# 本地代理口令：随机生成，不是 MiniMax 的 key
python3 -c 'import secrets; print(secrets.token_urlsafe(24))' > ~/.config/agy-minimax/local.token

chmod 600 ~/.config/agy-minimax/minimax.key ~/.config/agy-minimax/local.token
~~~

别搞混：gateway.apiKey 里填的是 local.token 的内容，**不是 MiniMax 的 key**。MiniMax 的 key 只给代理去请求上游用。

### 第 3 步：代理配置 ~/.config/agy-minimax/config.json

把教程里的 config.example.json 复制过去：

~~~sh
cp "$GUIDE/config.example.json" ~/.config/agy-minimax/config.json
chmod 600 ~/.config/agy-minimax/config.json
~~~

它的内容是：

~~~json
{
  "listen_host": "127.0.0.1",
  "listen_port": 8788,
  "upstream_url": "https://api.minimax.cn/anthropic/v1/messages",
  "default_model": "minimax-m4",
  "models": [
    {
      "alias": "minimax-m4",
      "upstream": "MiniMax-M4",
      "display_name": "MiniMax M4",
      "description": "MiniMax M4 via local agy-minimax proxy"
    },
    {
      "alias": "minimax-m3.1-flash",
      "upstream": "MiniMax-M3.1-Flash",
      "display_name": "MiniMax M3.1 Flash",
      "description": "MiniMax M3.1 Flash via local agy-minimax proxy"
    },
    {
      "alias": "deepseek-flash",
      "upstream": "DeepSeek-Flash",
      "display_name": "DeepSeek Flash",
      "description": "DeepSeek Flash via local agy-minimax proxy"
    }
  ],
  "default_max_tokens": 65536,
  "max_tokens_cap": 65536,
  "request_timeout": 600,
  "max_retries": 2
}
~~~

说明：models 是数组，alias 是出现在 URL 和 models.list 里的名字，upstream 是 MiniMax 平台上的真实模型名（大小写一致），display_name 是页面显示的名字。想加模型就往后加一项。

### 第 4 步：启动代理并做健康检查

~~~sh
~/.local/bin/agy-minimax start
~/.local/bin/agy-minimax status
curl -s http://127.0.0.1:8788/health
~~~

health 返回的 JSON 里能看到 service、default_model、models 三个 alias → upstream 的列表。

### 第 5 步：写 agy 的网关配置 ~/.gemini/config/config.json

这是最关键的共享文件。**如果它本来就有内容（plugins、userSettings 等），只能合并，不能覆盖。**
教程带的 merge-gateway-config.py 会做备份并只改 gateway 和 models 两个顶层键：

~~~sh
python3 "$GUIDE/merge-gateway-config.py"
~~~

它会备份原来的文件到 ~/.local/state/agy-minimax/backups/config.before-gateway.<时间>.json，然后写入这两块：

~~~json
{
  "gateway": {
    "enabled": true,
    "url": "http://127.0.0.1:8788",
    "wireProtocol": "genai",
    "apiKey": "把 ~/.config/agy-minimax/local.token 的内容填在这里"
  },
  "models": {
    "defaultModelId": "minimax-m4",
    "list": [
      {
        "modelId": "minimax-m4",
        "displayName": "MiniMax M4",
        "maxTokens": 1000000,
        "maxOutputTokens": 65535,
        "supportsImages": false
      },
      {
        "modelId": "minimax-m3.1-flash",
        "displayName": "MiniMax M3.1 Flash",
        "maxTokens": 1000000,
        "maxOutputTokens": 65535,
        "supportsImages": false
      },
      {
        "modelId": "deepseek-flash",
        "displayName": "DeepSeek Flash",
        "maxTokens": 1000000,
        "maxOutputTokens": 65535,
        "supportsImages": false
      }
    ]
  }
}
~~~

几个必须对的地方：
- gateway.enabled 必须是 true；
- gateway.url 就是 http://127.0.0.1:8788，不要在后面加路径；
- gateway.wireProtocol 必须是 genai（小写）；
- gateway.apiKey = local.token 的内容（本地口令，不是 MiniMax key）；
- models.list 里的 modelId 必须和 8788 配置里的 alias 一模一样；
- models.list 不写的话，Antigravity 页面会显示「0 个模型」；
- defaultModelId 仍用 minimax-m4（想换默认模型再改它）。

### 第 6 步：让 agy 重新读配置

- **电脑上**：改完 ~/.gemini/config/config.json 后，重新运行 agy 就行。
- **Android 的 AntiGem 上**：Antigravity hub 会缓存旧的模型和认证状态，必须让它重新加载。
  最省事：完全退出 AntiGem 再重新打开（注意：退出会把 8788 代理也带走，所以下一次启动要先把代理拉起来，见第 7 步）。
  也可以进入 Antigravity 页面点「刷新模型」。

### 第 7 步：让代理跟着 AntiGem 开机启动（只在 Android 的 AntiGem 需要）

AntiGem 有「设置 → 终端 → 启动命令」功能。加一条：

- 标题：agy-minimax 代理
- 命令：~/.local/bin/agy-minimax start 的绝对路径（在 AntiGem 终端里 echo $HOME 就能得到前缀，例如 /data/user/0/ai.antigem/files/home/.local/bin/agy-minimax start）
- 已启用：打开
- 延迟：5 秒

AntiGem 启动 5 秒后会自动开一个终端标签页跑这条命令；proxy 已经在跑时不会重复启动，可以不管那个标签页。

（可选）也可以把下面一行加到 ~/.zshrc 末尾，开终端就会拉起：

~~~sh
[ -x "$HOME/.local/bin/agy-minimax" ] && "$HOME/.local/bin/agy-minimax" start >/dev/null 2>&1
~~~

电脑上不需要 AntiGem：每次用之前手动运行 ~/.local/bin/agy-minimax start，或者用电脑自己的开机项 / 计划任务跑同一行。

---

## 5. 验证

依次跑：

~~~sh
~/.local/bin/agy-minimax status          # 应该显示：运行中：http://127.0.0.1:8788
curl -s http://127.0.0.1:8788/health     # 应该能列出 3 个模型
agy models                              # 应该能看到 minimax-m4 / minimax-m3.1-flash / deepseek-flash
~~~

（如果 agy models 里多出一行 MiniMax M4，是 ~/.gemini/antigravity-cli/settings.json 里旧的 customModels 条目，不影响使用。）

真正发一句话（不会启动 hub，只是测配置是否能通）：

~~~sh
agy --no-server --model minimax-m3.1-flash --print '请只回复：成功'
agy --no-server --model deepseek-flash --print '请只回复：成功'
~~~

返回「成功」就通了。也可以看代理日志确认实际打到哪个上游模型：

~~~sh
tail -n 20 ~/.local/state/agy-minimax/proxy.log
# 正常会看到：完成 model=MiniMax-M3.1-Flash ... / 完成 model=DeepSeek-Flash ...
~~~

最后回到 Antigravity 页面，点「刷新模型」；3 个模型都出现在模型选择里就大功告成。

---

## 6. 常见问题和排查

| 现象 | 原因 / 处理 |
| --- | --- |
| Antigravity 页面「无法确认所选提供商」 | 网关没生效，或 hub 还在用旧状态。确认 gateway.enabled=true、apiKey 是 local.token、然后重启 hub / 重开 AntiGem。 |
| 页面「0 个模型」 | ~/.gemini/config/config.json 缺 models 块，或 models.list 格式不对（modelId 要和 alias 一致）。补好后重新加载。 |
| 报 api error ... dial tcp 127.0.0.1:8788: connect: connection refused | 8788 代理没在跑。运行 ~/.local/bin/agy-minimax start。应用重启后代理可能被一起带走，所以要配第 7 步的启动命令。 |
| 报「未知模型」 | models.list / 代理 config 里的 modelId alias 没对上，或 upstream 模型名拼错（如把小写对不上）。回去核对 alias 和 upstream。 |
| 报错模型名 MiniMax-M4[1m] 未知 | 这个模型名不对，用 MiniMax-M4。 |
| gateway 配了但不能认证 | 检查 gateway.wireProtocol 是 genai、url 是 http://127.0.0.1:8788、gateway.apiKey 是 local.token 而不是 MiniMax 的 key。 |
| 改完配置还是旧模型列表 | hub 有缓存。完全重开 AntiGem（注意先确保代理能重新起来），或在页面点「刷新模型」。 |
| 代理挂了 | 没有自动回退，Antigravity 也不可用。重新运行 ~/.local/bin/agy-minimax start 即可。 |

安全提醒：listen_host 只能 127.0.0.1，不要改成 0.0.0.0；local.token 和 minimax.key 都是私密文件，不要发给别人；本教程里的示例都不含真 key。

---

## 7. 以后想再给代理加一个 MiniMax 模型

1. 看平台模型列表（第 3 节那条 curl），拿到准确的 id。
2. 在 ~/.config/agy-minimax/config.json 的 models 数组里加一行：alias、upstream、display_name。
3. 在 ~/.gemini/config/config.json 的 models.list 里加一个同名的 modelId 条目（displayName、maxTokens: 1000000、maxOutputTokens: 65535、supportsImages: false）。
4. ~/.local/bin/agy-minimax restart 重启代理，再让 hub 重新加载/重开 AntiGem，点刷新模型。
5. 用 agy --no-server --model <alias> --print '请只回复：成功' 验证。

---

## 8. 回滚

- 只关网关：把 ~/.gemini/config/config.json 的 gateway.enabled 改成 false（或恢复 merge 前的备份）。
- 备份文件在 ~/.local/state/agy-minimax/backups/（merge 脚本每次会写 config.before-gateway.<时间>.json）。
- 停代理：~/.local/bin/agy-minimax stop。
- 这台机器本次改造前还留了这些备份：config.before-gateway.20261227-145233.json、config.before-models.20261227-150810.json、config.before-multimodel.20261227-162001.json、ag-config.before-multimodel.20261227-162001.json、proxy.before-multimodel.20261227-162001.py。

---

## 9. 限制和注意

- 这是“企业网关 + 本地协议转换”的组合，不是官方支持的接法；agy 升级可能改协议或配置字段。升级后先从 agy models / 实际发一句开始验证。本机验证版本：agy 1.6.4。
- 网关模式启用后，Google 原生模型会被完全替换，不会自动回退。全部请求只走本地 8788 代理。
- 当前 supportsImages=false，只支持文本和工具调用；图片/音频/PDF 暂不支持。
- 联网搜索等 Google 原生工具不可用。
- 代理只监听 127.0.0.1，只能本机用；不要把端口暴露出去。
