#!/usr/bin/env python3
"""Local Gemini API -> MiniMax Anthropic-compatible proxy.

Listens on 127.0.0.1 only. The local token (GEMINI_API_KEY in agy) is
validated on every request. The real MiniMax key stays in minimax.key and is
only sent to the configured upstream. Request/response bodies and secrets are
never written to the log.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

HOME = os.path.expanduser("~")
CONFIG_DIR = os.path.join(HOME, ".config", "agy-minimax")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
TOKEN_PATH = os.path.join(CONFIG_DIR, "local.token")
KEY_PATH = os.path.join(CONFIG_DIR, "minimax.key")

MAX_REQUEST_BODY = 64 * 1024 * 1024
RETRYABLE_STATUS = {429, 500, 502, 503, 504, 529}
DROP_SCHEMA_KEYS = {"$schema", "$id", "$comment"}
STOP_REASON_MAP = {
    "end_turn": "STOP",
    "stop_sequence": "STOP",
    "tool_use": "STOP",
    "pause_turn": "STOP",
    "max_tokens": "MAX_TOKENS",
    "model_context_window_exceeded": "MAX_TOKENS",
    "refusal": "SAFETY",
}

log = logging.getLogger("agy-minimax-proxy")


def load_config() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    required = ["listen_host", "listen_port", "upstream_url"]
    for key in required:
        if key not in cfg:
            raise RuntimeError(f"config.json 缺少字段: {key}")
    return cfg


def load_models(cfg: dict) -> list:
    raw = cfg.get("models")
    models = []
    if isinstance(raw, list):
        seen = set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            alias = str(item.get("alias") or "").strip()
            upstream = str(item.get("upstream") or "").strip()
            if not alias or not upstream or alias in seen:
                continue
            seen.add(alias)
            display = str(item.get("display_name") or alias).strip()
            models.append(
                {
                    "alias": alias,
                    "upstream": upstream,
                    "display_name": display,
                    "description": str(
                        item.get("description") or f"{display} via local agy-minimax proxy"
                    ),
                }
            )
    if models:
        return models
    # 兼容旧版单模型配置
    alias = str(cfg.get("model_alias") or "").strip()
    upstream = str(cfg.get("upstream_model") or "").strip()
    if alias and upstream:
        display = str(cfg.get("display_name") or alias).strip()
        return [
            {
                "alias": alias,
                "upstream": upstream,
                "display_name": display,
                "description": f"{display} via local agy-minimax proxy",
            }
        ]
    raise RuntimeError("config.json 缺少 models 配置")


CFG = load_config()
MODELS = load_models(CFG)
MODEL_BY_ALIAS = {m["alias"]: m for m in MODELS}
DEFAULT_MODEL = next(
    (m for m in MODELS if m["alias"] == CFG.get("default_model")), MODELS[0]
)


def resolve_model(name: str):
    key = str(name or "").strip()
    if key.startswith("models/"):
        key = key[len("models/"):]
    model = MODEL_BY_ALIAS.get(key)
    if model is not None:
        return model
    low = key.lower()
    for item in MODELS:
        if item["upstream"].lower() == low:
            return item
    return None


def read_secret(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def sanitize_text(text: str, secret: str = "") -> str:
    if secret:
        text = text.replace(secret, "<key>")
    return " ".join(str(text).split())[:500]


class ClientError(Exception):
    def __init__(self, message: str, code: int = 400, status: str = "INVALID_ARGUMENT"):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


class UpstreamError(Exception):
    def __init__(self, status: int, message: str, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.message = message
        self.retryable = retryable


class ClientGone(Exception):
    pass


# ---------------------------------------------------------------------------
# Gemini request -> Anthropic request
# ---------------------------------------------------------------------------


def clean_schema(node):
    if isinstance(node, dict):
        return {k: clean_schema(v) for k, v in node.items() if k not in DROP_SCHEMA_KEYS}
    if isinstance(node, list):
        return [clean_schema(v) for v in node]
    return node


def join_text_parts(parts) -> str:
    texts = []
    if not isinstance(parts, list):
        return ""
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("thought") is True:
            continue
        text = part.get("text")
        if isinstance(text, str) and text:
            texts.append(text)
    return "\n\n".join(texts)


def response_to_text(value) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False)


def convert_contents(contents) -> list:
    if not isinstance(contents, list):
        return []
    messages = []
    pending_calls = []
    id_map = {}
    tool_counter = 0

    def new_tool_id() -> str:
        nonlocal tool_counter
        tool_counter += 1
        return f"toolu_{tool_counter:04d}"

    def add_message(role: str, blocks: list) -> None:
        if not blocks:
            return
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"].extend(blocks)
        else:
            messages.append({"role": role, "content": blocks})

    for item in contents:
        if not isinstance(item, dict):
            continue
        role_in = str(item.get("role") or "user").lower()
        is_model = role_in in ("model", "assistant")
        parts = item.get("parts") or []

        assistant_blocks = []
        local_calls = []
        result_blocks = []
        user_blocks = []

        for part in parts:
            if not isinstance(part, dict):
                continue
            fr = part.get("functionResponse")
            if isinstance(fr, dict):
                name = str(fr.get("name") or "")
                fr_id = fr.get("id")
                tid = id_map.get(fr_id) if isinstance(fr_id, str) else None
                if tid is None:
                    for i, (pid, pname) in enumerate(pending_calls):
                        if pname == name:
                            tid = pid
                            pending_calls.pop(i)
                            break
                elif any(pid == tid for pid, _ in pending_calls):
                    pending_calls = [(pid, pn) for pid, pn in pending_calls if pid != tid]
                if tid is None and pending_calls:
                    tid = pending_calls.pop(0)[0]
                if tid is None:
                    log.warning("发现没有匹配工具调用的 functionResponse: name=%s", name[:80])
                    continue
                tb = {
                    "type": "tool_result",
                    "tool_use_id": tid,
                    "content": response_to_text(fr.get("response")),
                }
                if fr.get("isError") is True or part.get("isError") is True:
                    tb["is_error"] = True
                result_blocks.append(tb)
                continue

            fc = part.get("functionCall")
            if isinstance(fc, dict):
                name = str(fc.get("name") or "")
                if not name:
                    continue
                args = fc.get("args")
                if not isinstance(args, dict):
                    args = {} if args is None else {"value": args}
                tid = new_tool_id()
                fc_id = fc.get("id")
                if isinstance(fc_id, str) and fc_id:
                    id_map[fc_id] = tid
                local_calls.append((tid, name))
                assistant_blocks.append(
                    {"type": "tool_use", "id": tid, "name": name, "input": args}
                )
                continue

            if part.get("thought") is True:
                continue

            text = part.get("text")
            if isinstance(text, str) and text:
                if is_model:
                    assistant_blocks.append({"type": "text", "text": text})
                else:
                    user_blocks.append({"type": "text", "text": text})
                continue

            inline = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline, dict) and not is_model:
                mime = str(inline.get("mimeType") or inline.get("mime_type") or "")
                data = inline.get("data")
                if mime.startswith("image/") and isinstance(data, str) and data:
                    user_blocks.append(
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": mime, "data": data},
                        }
                    )

        if assistant_blocks:
            if local_calls:
                pending_calls = local_calls
            add_message("assistant", assistant_blocks)
        if result_blocks or user_blocks:
            # Anthropic expects tool_result blocks at the start of the user turn.
            add_message("user", result_blocks + user_blocks)

    return messages


def convert_tools(gemini_tools) -> list:
    tools = []
    for tool in gemini_tools or []:
        if not isinstance(tool, dict):
            continue
        declarations = tool.get("functionDeclarations") or tool.get("function_declarations") or []
        for fd in declarations:
            if not isinstance(fd, dict):
                continue
            name = str(fd.get("name") or "")
            if not name:
                continue
            schema = fd.get("parametersJsonSchema")
            if schema is None:
                schema = fd.get("parameters")
            if not isinstance(schema, dict):
                schema = {"type": "object", "properties": {}}
            schema = clean_schema(schema)
            if "type" not in schema:
                schema["type"] = "object"
            if schema.get("type") == "object" and "properties" not in schema:
                schema["properties"] = {}
            tools.append(
                {
                    "name": name,
                    "description": str(fd.get("description") or ""),
                    "input_schema": schema,
                }
            )
    return tools


def convert_tool_choice(req: dict, tools: list):
    if not tools:
        return None
    tool_config = req.get("toolConfig") or req.get("tool_config") or {}
    if not isinstance(tool_config, dict):
        return None
    fc_config = tool_config.get("functionCallingConfig") or tool_config.get("function_calling_config") or {}
    if not isinstance(fc_config, dict):
        return None
    mode = str(fc_config.get("mode") or "").upper()
    if not mode or mode in ("MODE_UNSPECIFIED", "AUTO", "VALIDATED"):
        return {"type": "auto"} if mode == "AUTO" else None
    if mode == "NONE":
        return {"type": "none"}
    if mode == "ANY":
        names = fc_config.get("allowedFunctionNames") or fc_config.get("allowed_function_names") or []
        known = {t["name"] for t in tools}
        names = [n for n in names if isinstance(n, str) and n in known]
        if len(names) == 1:
            return {"type": "tool", "name": names[0]}
        return {"type": "any"}
    return None


def build_upstream_payload(req: dict, stream: bool, upstream_model: str) -> dict:
    system_instruction = req.get("systemInstruction") or req.get("system_instruction")
    if isinstance(system_instruction, dict):
        system_text = join_text_parts(system_instruction.get("parts"))
    elif isinstance(system_instruction, str):
        system_text = system_instruction
    else:
        system_text = ""

    messages = convert_contents(req.get("contents"))
    if not messages:
        raise ClientError("请求中没有可转换的对话内容")

    gen = req.get("generationConfig") or req.get("generation_config") or {}
    if not isinstance(gen, dict):
        gen = {}

    max_tokens = gen.get("maxOutputTokens")
    if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens <= 0:
        max_tokens = int(CFG.get("default_max_tokens", 65536))
    max_tokens = min(max_tokens, int(CFG.get("max_tokens_cap", 65536)))
    max_tokens = max(1, max_tokens)

    payload = {
        "model": str(upstream_model),
        "max_tokens": max_tokens,
        "messages": messages,
        "stream": bool(stream),
    }
    if system_text:
        payload["system"] = system_text

    temperature = gen.get("temperature")
    if isinstance(temperature, (int, float)) and not isinstance(temperature, bool) and 0 <= temperature <= 1:
        payload["temperature"] = float(temperature)
    top_p = gen.get("topP")
    if isinstance(top_p, (int, float)) and not isinstance(top_p, bool) and 0 < top_p <= 1:
        payload["top_p"] = float(top_p)
    top_k = gen.get("topK")
    if isinstance(top_k, int) and not isinstance(top_k, bool) and top_k > 0:
        payload["top_k"] = top_k
    stops = gen.get("stopSequences")
    if isinstance(stops, list) and stops:
        payload["stop_sequences"] = [str(x) for x in stops[:16]]

    tools = convert_tools(req.get("tools"))
    if tools:
        payload["tools"] = tools
        tool_choice = convert_tool_choice(req, tools)
        if tool_choice:
            payload["tool_choice"] = tool_choice
    return payload


# ---------------------------------------------------------------------------
# Anthropic response -> Gemini response
# ---------------------------------------------------------------------------


def map_stop_reason(reason) -> str:
    if not reason:
        return "STOP"
    return STOP_REASON_MAP.get(str(reason), "STOP")


def merge_usage(acc: dict, new) -> None:
    if not isinstance(new, dict):
        return
    for key, value in new.items():
        if key == "output_tokens_details" and isinstance(value, dict):
            details = acc.setdefault(key, {})
            for k2, v2 in value.items():
                if isinstance(v2, (int, float)) and not isinstance(v2, bool):
                    details[k2] = int(v2)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            if value != 0 or key not in acc:
                acc[key] = int(value)


def usage_metadata(usage: dict) -> dict:
    usage = usage if isinstance(usage, dict) else {}
    input_tokens = int(usage.get("input_tokens") or 0)
    cache_read = int(usage.get("cache_read_input_tokens") or 0)
    cache_create = usage.get("cache_creation_input_tokens") or 0
    if not isinstance(cache_create, (int, float)) or isinstance(cache_create, bool):
        cache_create = 0
    output_tokens = int(usage.get("output_tokens") or 0)
    prompt_tokens = input_tokens + cache_read + int(cache_create)
    meta = {
        "promptTokenCount": prompt_tokens,
        "candidatesTokenCount": output_tokens,
        "totalTokenCount": prompt_tokens + output_tokens,
    }
    if cache_read:
        meta["cachedContentTokenCount"] = cache_read
    details = usage.get("output_tokens_details") or {}
    thinking_tokens = 0
    if isinstance(details, dict):
        thinking_tokens = int(details.get("thinking_tokens") or 0)
    if thinking_tokens:
        meta["thoughtsTokenCount"] = thinking_tokens
    return meta


def extract_upstream_error(body: str) -> str:
    text = body.strip()
    try:
        obj = json.loads(text)
    except Exception:
        return text[:400] or "上游返回空错误"
    if isinstance(obj, dict):
        err = obj.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or err.get("type") or text)[:400]
        if err:
            return str(err)[:400]
        if obj.get("message"):
            return str(obj.get("message"))[:400]
    return text[:400]


def open_upstream(payload: dict, stream: bool, key: str):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": "Bearer " + key,
        "X-Api-Key": key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
        "accept": "text/event-stream" if stream else "application/json",
        "accept-encoding": "identity",
        "user-agent": "agy-minimax-proxy/1.0",
    }
    attempts = max(1, int(CFG.get("max_retries", 2)) + 1)
    last_error = None
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(
                CFG["upstream_url"], data=data, headers=headers, method="POST"
            )
            return urllib.request.urlopen(req, timeout=float(CFG.get("request_timeout", 600)))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            message = sanitize_text(extract_upstream_error(raw), key)
            last_error = UpstreamError(exc.code, message, exc.code in RETRYABLE_STATUS)
            if last_error.retryable and attempt < attempts - 1:
                time.sleep(min(1.5 * (attempt + 1), 4.0))
                continue
            raise last_error
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = UpstreamError(502, sanitize_text(str(exc), key), True)
            if attempt < attempts - 1:
                time.sleep(min(1.5 * (attempt + 1), 4.0))
                continue
            raise last_error
    raise last_error or UpstreamError(502, "上游请求失败")


def iter_anthropic_sse(response):
    event = None
    data_lines = []
    for raw_line in response:
        line = raw_line.decode("utf-8", "replace").rstrip("\r\n")
        if line == "":
            if data_lines:
                yield event, "\n".join(data_lines)
            event = None
            data_lines = []
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            value = line[5:]
            if value.startswith(" "):
                value = value[1:]
            data_lines.append(value)
    if data_lines:
        yield event, "\n".join(data_lines)


def gemini_chunk(parts=None, finish_reason=None, usage=None, model=None) -> dict:
    candidate = {"index": 0}
    if parts is not None:
        candidate["content"] = {"role": "model", "parts": parts}
    if finish_reason:
        candidate["finishReason"] = finish_reason
    result = {"candidates": [candidate]}
    if usage is not None:
        result["usageMetadata"] = usage
    if model:
        result["modelVersion"] = model
    return result


def convert_nonstream_response(obj: dict, model_alias: str) -> dict:
    parts = []
    for block in obj.get("content") or []:
        if not isinstance(block, dict):
            continue
        block_type = block.get("type")
        if block_type == "text":
            text = block.get("text")
            if isinstance(text, str) and text:
                parts.append({"text": text})
        elif block_type == "tool_use":
            name = str(block.get("name") or "")
            if not name:
                continue
            args = block.get("input")
            if not isinstance(args, dict):
                args = {} if args is None else {"value": args}
            parts.append({"functionCall": {"name": name, "args": args}})
    if not parts:
        parts = [{"text": ""}]
    return {
        "candidates": [
            {
                "content": {"role": "model", "parts": parts},
                "finishReason": map_stop_reason(obj.get("stop_reason")),
                "index": 0,
            }
        ],
        "usageMetadata": usage_metadata(obj.get("usage") or {}),
        "modelVersion": model_alias,
    }


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "agy-minimax-proxy/1.0"
    sys_version = ""

    def log_message(self, fmt, *args):
        return

    # -- response helpers ---------------------------------------------------
    def send_json(self, code: int, obj: dict) -> None:
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(data)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_error_json(self, code: int, message: str, status: str = "INVALID_ARGUMENT") -> None:
        self.send_json(
            code,
            {"error": {"code": code, "message": message, "status": status}},
        )

    @staticmethod
    def status_for_code(code: int) -> str:
        return {
            400: "INVALID_ARGUMENT",
            401: "UNAUTHENTICATED",
            403: "PERMISSION_DENIED",
            404: "NOT_FOUND",
            413: "INVALID_ARGUMENT",
            429: "RESOURCE_EXHAUSTED",
            500: "INTERNAL",
            502: "UNAVAILABLE",
            503: "UNAVAILABLE",
        }.get(code, "INTERNAL")

    def send_upstream_error(self, exc: UpstreamError) -> None:
        if exc.status in (401, 403):
            client_code = 502
            message = f"MiniMax 上游鉴权失败（{exc.status}）：{exc.message}"
        elif exc.status == 429:
            client_code = 429
            message = f"MiniMax 上游限流（429）：{exc.message}"
        elif 400 <= exc.status < 500:
            client_code = 400
            message = f"MiniMax 上游拒绝请求（{exc.status}）：{exc.message}"
        else:
            client_code = 502
            message = f"MiniMax 上游不可用（{exc.status}）：{exc.message}"
        self.send_error_json(client_code, message, self.status_for_code(client_code))

    # -- request helpers ----------------------------------------------------
    def read_body(self) -> bytes:
        transfer = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in transfer:
            chunks = []
            total = 0
            while True:
                line = self.rfile.readline(65536)
                if not line:
                    raise ClientError("读取分块请求体失败")
                try:
                    size = int(line.split(b";", 1)[0].strip(), 16)
                except ValueError:
                    raise ClientError("分块请求体格式错误")
                if size == 0:
                    while True:
                        trailer = self.rfile.readline(65536)
                        if trailer in (b"\r\n", b"\n", b""):
                            break
                    break
                total += size
                if total > MAX_REQUEST_BODY:
                    raise ClientError("请求体过大", 413, "INVALID_ARGUMENT")
                chunk = self.rfile.read(size)
                if len(chunk) != size:
                    raise ClientError("读取请求体失败")
                chunks.append(chunk)
                self.rfile.read(2)
            return b"".join(chunks)

        length_header = self.headers.get("Content-Length")
        if not length_header:
            return b""
        try:
            length = int(length_header)
        except ValueError:
            raise ClientError("Content-Length 无效")
        if length <= 0:
            return b""
        if length > MAX_REQUEST_BODY:
            raise ClientError("请求体过大", 413, "INVALID_ARGUMENT")
        body = self.rfile.read(length)
        if len(body) != length:
            raise ClientError("读取请求体失败")
        return body

    def read_json_body(self) -> dict:
        body = self.read_body()
        if not body:
            raise ClientError("请求体为空")
        try:
            obj = json.loads(body.decode("utf-8"))
        except Exception:
            raise ClientError("请求体不是有效的 JSON")
        if not isinstance(obj, dict):
            raise ClientError("请求体必须是 JSON 对象")
        return obj

    def is_authorized(self, query: dict) -> bool:
        expected = read_secret(TOKEN_PATH)
        if not expected:
            log.error("本地口令文件缺失: %s", TOKEN_PATH)
            return False
        supplied = self.headers.get("X-Goog-Api-Key")
        if not supplied:
            auth = self.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                supplied = auth[7:].strip()
        if not supplied:
            values = query.get("key") or []
            supplied = values[0] if values else None
        if not supplied:
            return False
        return hmac.compare_digest(supplied.strip().encode("utf-8"), expected.encode("utf-8"))

    def require_auth(self, query: dict) -> bool:
        if self.is_authorized(query):
            return True
        log.warning("拒绝未授权请求: %s %s", self.command, self.client_address[0])
        self.send_error_json(401, "本地代理口令无效或缺失", "UNAUTHENTICATED")
        return False

    @staticmethod
    def model_info(model: dict) -> dict:
        return {
            "name": f"models/{model['alias']}",
            "version": "001",
            "displayName": model["display_name"],
            "description": model["description"],
            "inputTokenLimit": 1000000,
            "outputTokenLimit": int(CFG.get("max_tokens_cap", 65536)),
            "supportedGenerationMethods": [
                "generateContent",
                "streamGenerateContent",
                "countTokens",
            ],
        }

    # -- route handlers -----------------------------------------------------
    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        if path == "/health":
            self.send_json(
                200,
                {
                    "status": "ok",
                    "service": "agy-minimax-proxy",
                    "port": int(CFG["listen_port"]),
                    "default_model": DEFAULT_MODEL["alias"],
                    "models": [
                        {"alias": m["alias"], "upstream": m["upstream"]}
                        for m in MODELS
                    ],
                },
            )
            return
        if re.match(r"^/(?:v1beta|v1)/models/?$", path):
            if not self.require_auth(query):
                return
            self.send_json(200, {"models": [self.model_info(m) for m in MODELS]})
            return
        match = re.match(r"^/(?:v1beta|v1)/models/([^/]+)/?$", path)
        if match and not path.rstrip("/").endswith(":streamGenerateContent"):
            if not self.require_auth(query):
                return
            model = resolve_model(match.group(1))
            if model is None:
                self.send_error_json(404, "未知模型", "NOT_FOUND")
                return
            self.send_json(200, self.model_info(model))
            return
        self.send_error_json(404, "接口不存在", "NOT_FOUND")

    def do_POST(self) -> None:
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        match = re.match(
            r"^/(?:v1beta|v1)/models/(.+?):(streamGenerateContent|generateContent|countTokens)$",
            path,
        )
        if not match:
            self.send_error_json(404, "接口不存在", "NOT_FOUND")
            return
        if not self.require_auth(query):
            return
        requested_model = match.group(1)
        action = match.group(2)
        started = time.monotonic()
        try:
            req = self.read_json_body()
        except ClientError as exc:
            self.send_error_json(exc.code, exc.message, exc.status)
            return
        try:
            if action == "countTokens":
                self.handle_count_tokens(req)
            elif action == "streamGenerateContent":
                self.handle_generate(req, requested_model, stream=True, started=started)
            else:
                self.handle_generate(req, requested_model, stream=False, started=started)
        except ClientError as exc:
            log.info(
                "请求失败 model=%s action=%s: %s",
                requested_model[:80],
                action,
                sanitize_text(exc.message),
            )
            self.send_error_json(exc.code, exc.message, exc.status)
        except Exception as exc:  # never leak body or key
            log.exception("处理请求时发生内部错误")
            try:
                self.send_error_json(500, "本地代理内部错误", "INTERNAL")
            except Exception:
                pass

    def handle_count_tokens(self, req: dict) -> None:
        raw = json.dumps(req, ensure_ascii=False)
        total = max(1, (len(raw) + 3) // 4)
        self.send_json(200, {"totalTokens": total})

    def handle_generate(self, req: dict, requested_model: str, stream: bool, started: float) -> None:
        model = resolve_model(requested_model)
        if model is None:
            self.send_error_json(404, f"未知模型: {requested_model[:80]}", "NOT_FOUND")
            return
        key = read_secret(KEY_PATH)
        if not key:
            self.send_error_json(
                503,
                "MiniMax 密钥文件缺失或为空，请检查 ~/.config/agy-minimax/minimax.key",
                "UNAVAILABLE",
            )
            return
        payload = build_upstream_payload(req, stream, model["upstream"])
        try:
            upstream = open_upstream(payload, stream, key)
        except UpstreamError as exc:
            log.warning(
                "上游请求失败 model=%s status=%s: %s",
                payload["model"],
                exc.status,
                sanitize_text(exc.message, key),
            )
            self.send_upstream_error(exc)
            return

        if not stream:
            try:
                raw = upstream.read()
            finally:
                try:
                    upstream.close()
                except Exception:
                    pass
            try:
                obj = json.loads(raw.decode("utf-8", "replace"))
                if not isinstance(obj, dict) or "content" not in obj:
                    raise ValueError("bad response shape")
            except Exception:
                log.warning("上游返回了无法解析的非流式响应 model=%s", payload["model"])
                self.send_error_json(502, "MiniMax 上游返回了无法解析的响应", "UNAVAILABLE")
                return
            converted = convert_nonstream_response(obj, model["alias"])
            self.send_json(200, converted)
            usage = converted.get("usageMetadata", {})
            log.info(
                "完成 model=%s stream=0 ms=%d prompt=%s output=%s finish=%s",
                payload["model"],
                int((time.monotonic() - started) * 1000),
                usage.get("promptTokenCount", 0),
                usage.get("candidatesTokenCount", 0),
                converted["candidates"][0].get("finishReason"),
            )
            return

        self.stream_response(upstream, payload, started, model["alias"])

    def stream_response(self, upstream, payload: dict, started: float, model_alias: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        def emit(obj: dict) -> None:
            try:
                data = (
                    "data: "
                    + json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
                    + "\n\n"
                )
                self.wfile.write(data.encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                raise ClientGone()

        blocks = {}
        usage_acc = {}
        finish_reason = "STOP"
        saw_error = False
        saw_stop = False
        try:
            for event, data in iter_anthropic_sse(upstream):
                try:
                    obj = json.loads(data)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                etype = obj.get("type") or event or ""
                if etype == "message_start":
                    message = obj.get("message") or {}
                    if isinstance(message, dict):
                        merge_usage(usage_acc, message.get("usage"))
                elif etype == "content_block_start":
                    idx = obj.get("index")
                    cb = obj.get("content_block") or {}
                    if not isinstance(cb, dict):
                        cb = {}
                    blocks[idx] = {
                        "type": cb.get("type"),
                        "name": cb.get("name"),
                        "input": cb.get("input"),
                        "json": "",
                    }
                elif etype == "content_block_delta":
                    idx = obj.get("index")
                    delta = obj.get("delta") or {}
                    if not isinstance(delta, dict):
                        continue
                    dtype = delta.get("type")
                    if dtype == "text_delta":
                        text = delta.get("text")
                        if isinstance(text, str) and text:
                            emit(gemini_chunk(parts=[{"text": text}], model=model_alias))
                    elif dtype == "input_json_delta":
                        block = blocks.get(idx)
                        if block is not None:
                            piece = delta.get("partial_json")
                            if isinstance(piece, str):
                                block["json"] += piece
                    # thinking_delta / signature_delta are intentionally dropped
                elif etype == "content_block_stop":
                    idx = obj.get("index")
                    block = blocks.get(idx)
                    if block is not None and block.get("type") == "tool_use":
                        name = str(block.get("name") or "")
                        args = block.get("input")
                        if not isinstance(args, dict):
                            args = {} if args is None else {"value": args}
                        raw_json = (block.get("json") or "").strip()
                        if raw_json:
                            try:
                                parsed = json.loads(raw_json)
                                if isinstance(parsed, dict):
                                    args = parsed
                            except Exception:
                                log.warning("工具调用参数不是合法 JSON: tool=%s", name[:80])
                        if name:
                            emit(
                                gemini_chunk(
                                    parts=[{"functionCall": {"name": name, "args": args}}],
                                    model=model_alias,
                                )
                            )
                elif etype == "message_delta":
                    delta = obj.get("delta") or {}
                    if isinstance(delta, dict) and delta.get("stop_reason"):
                        finish_reason = map_stop_reason(delta.get("stop_reason"))
                    merge_usage(usage_acc, obj.get("usage"))
                elif etype == "message_stop":
                    saw_stop = True
                    break
                elif etype == "error":
                    err_obj = obj.get("error") if isinstance(obj.get("error"), dict) else obj
                    message = sanitize_text(str(err_obj.get("message") or "上游流式错误"))
                    log.warning("上游流式错误 model=%s: %s", payload.get("model"), message)
                    emit(
                        {
                            "error": {
                                "code": 502,
                                "message": "MiniMax 上游流式错误：" + message,
                                "status": "UNAVAILABLE",
                            }
                        }
                    )
                    saw_error = True
                    break
            if not saw_error:
                usage = usage_metadata(usage_acc)
                emit(
                    gemini_chunk(
                        finish_reason=finish_reason,
                        usage=usage,
                        model=model_alias,
                    )
                )
                log.info(
                    "完成 model=%s stream=1 ms=%d prompt=%s output=%s finish=%s complete=%s",
                    payload.get("model"),
                    int((time.monotonic() - started) * 1000),
                    usage.get("promptTokenCount", 0),
                    usage.get("candidatesTokenCount", 0),
                    finish_reason,
                    saw_stop,
                )
        except ClientGone:
            log.info("客户端提前断开 model=%s stream=1", payload.get("model"))
        except Exception as exc:
            log.warning("读取上游流时出错 model=%s: %s", payload.get("model"), sanitize_text(str(exc)))
            try:
                emit(
                    {
                        "error": {
                            "code": 502,
                            "message": "读取 MiniMax 上游流失败",
                            "status": "UNAVAILABLE",
                        }
                    }
                )
            except Exception:
                pass
        finally:
            try:
                upstream.close()
            except Exception:
                pass


class ProxyServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )
    host = str(CFG["listen_host"])
    port = int(CFG["listen_port"])
    if host not in ("127.0.0.1", "localhost", "::1"):
        log.error("出于安全考虑，只允许监听本机回环地址，当前配置: %s", host)
        return 2
    try:
        server = ProxyServer((host, port), ProxyHandler)
    except OSError as exc:
        log.error("无法监听 %s:%d: %s", host, port, exc)
        return 1

    def stop(signum, frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log.info(
        "代理已启动 http://%s:%d upstream=%s models=%s",
        host,
        port,
        CFG["upstream_url"],
        ",".join(f"{m['alias']}->{m['upstream']}" for m in MODELS),
    )
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        log.info("代理已停止")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
