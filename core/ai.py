"""可选 AI 增强层（OpenAI 兼容协议）。

定位：**离线规则引擎永远是主输出，AI 只做两件事**——
  1. 把规则引擎给出的结论重新组织成更顺的大白话；
  2. 结合本机快照补充针对性建议。

所以 AI 挂了、Key 错了、断网了，软件功能一个都不少，
只是少了一段"人味儿更足的复述"。这一点写进 README，也写进 UI。

兼容任何 OpenAI 格式的 /chat/completions 端点：
DeepSeek / OpenAI / Moonshot / 通义 / Ollama(http://127.0.0.1:11434/v1) / LM Studio / vLLM。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from . import wininfo

SYSTEM_PROMPT = """你是 Windows 系统故障诊断专家，但你的读者是完全不懂电脑的普通人。

你会收到一份"离线规则引擎的分析结果"，它的错误码识别是准确的、可信的。
你的任务是：用大白话重述它，并补充针对这台机器的具体建议。

硬性规则：
1. 不要编造新的错误码、驱动名、注册表路径。规则引擎没给的，你不许加。
2. 不要重复罗列原始错误码，读者已经看到了。直接说"这意味着什么"。
3. 第一句话必须是结论，控制在 40 字内，让人一眼看懂严重不严重、要不要慌。
4. 用第二人称"你"，别用"用户""该计算机"这种公文腔。
5. 修的时候按"最省事的先试"排序，并说明每步大概要多久、有没有风险。
6. 输出纯文本 Markdown，只用三级标题、短段落、有序列表。总长度不超过 400 字。
7. 如果证据不足以下结论，就直说"信息不够，先补这一步"，不要猜。

输出结构：
### 说人话
（一段结论）
### 为什么会这样
（2-3 句机制，用比喻讲清楚）
### 你现在该做什么
（有序步骤，每步一句话）
### 别踩的坑
（可选，最多 2 条，讲常见误区）"""


class AIError(RuntimeError):
    pass


def _post(url: str, payload: dict[str, Any], api_key: str, timeout: float) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "application/json")
    if api_key:
        request.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:600]
        raise AIError(f"接口返回 HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise AIError(f"连不上接口: {exc.reason}") from exc
    except TimeoutError as exc:
        raise AIError(f"接口超时（{timeout:.0f} 秒）") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AIError(f"接口返回的不是 JSON: {raw[:200]}") from exc


def _endpoint(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise AIError("没有配置接口地址")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def build_messages(result: dict[str, Any], system_info: dict[str, Any] | None) -> list[dict[str, str]]:
    """把离线结果整理成模型可读的上下文。只给事实，不给措辞。"""
    verdict = result.get("verdict", {})
    lines: list[str] = []
    lines.append("## 离线引擎的识别结果")
    lines.append(f"- 标题: {verdict.get('title', '')}")
    lines.append(f"- 一句话结论: {verdict.get('plain', '')}")
    lines.append(f"- 严重度: {verdict.get('severity_label', '')}")
    lines.append(f"- 置信度: {int(float(verdict.get('confidence', 0) or 0) * 100)}%")
    lines.append(f"- 分类: {verdict.get('category', '')}")
    if result.get("codes"):
        lines.append(f"- 命中的错误码: {', '.join(result['codes'])}")
    if verdict.get("meaning"):
        lines.append(f"- 机制说明: {verdict['meaning']}")
    if result.get("causes"):
        lines.append("- 已收录原因: " + "; ".join(result["causes"]))
    if result.get("fixes"):
        steps = [f"{i}. {f.get('title', '')} — {f.get('detail', '')}" for i, f in enumerate(result["fixes"], 1)]
        lines.append("- 已收录步骤: " + " | ".join(steps))

    signals = result.get("signals") or []
    if signals:
        raw = ", ".join(f"{s.get('kind')}:{s.get('raw')}" for s in signals[:8])
        lines.append(f"- 输入里抽取到的原始信号: {raw}")

    diagnostics = result.get("diagnostics") or []
    for note in diagnostics[:4]:
        lines.append(f"- 诊断备注: {note.get('title', '')} — {note.get('text', '')}")

    lines.append("")
    lines.append("## 用户原始输入（节选）")
    query = str(result.get("query") or "")[:1200]
    lines.append(query if query else "（无）")

    if system_info and system_info.get("available"):
        context = wininfo.context_for_ai(system_info)
        if context:
            lines.append("")
            lines.append("## 这台机器的现状")
            lines.append(context)

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def enrich(result: dict[str, Any], settings: dict[str, Any], system_info: dict[str, Any] | None = None) -> dict[str, Any]:
    """返回 {"used": bool, "text": str, "model": str, "error": str}。永不抛异常。"""
    outcome: dict[str, Any] = {"used": False, "text": "", "model": "", "error": ""}
    if not settings.get("ai_enabled"):
        return outcome
    api_key = str(settings.get("ai_api_key") or "").strip()
    base_url = str(settings.get("ai_base_url") or "").strip()
    model = str(settings.get("ai_model") or "").strip()
    timeout = float(settings.get("ai_timeout") or 45)

    if not base_url or not model:
        outcome["error"] = "AI 未配置完整（缺接口地址或模型名）"
        return outcome
    try:
        endpoint = _endpoint(base_url)
    except AIError as exc:
        outcome["error"] = str(exc)
        return outcome

    payload = {
        "model": model,
        "messages": build_messages(result, system_info),
        "temperature": float(settings.get("ai_temperature") or 0.3),
        "max_tokens": 900,
        "stream": False,
    }
    try:
        data = _post(endpoint, payload, api_key, timeout)
    except AIError as exc:
        outcome["error"] = str(exc)
        return outcome
    except Exception as exc:  # noqa: BLE001 - 任何异常都不许打断主流程
        outcome["error"] = f"AI 调用异常: {exc}"
        return outcome

    choices = data.get("choices") or []
    if not choices:
        outcome["error"] = "接口没有返回内容"
        return outcome
    message = choices[0].get("message") or {}
    text = str(message.get("content") or "").strip()
    if not text:
        outcome["error"] = "接口返回了空内容"
        return outcome

    outcome.update({"used": True, "text": text, "model": str(data.get("model") or model)})
    return outcome


def test_connection(settings: dict[str, Any]) -> dict[str, Any]:
    """设置页的「测试连接」。"""
    base_url = str(settings.get("ai_base_url") or "").strip()
    model = str(settings.get("ai_model") or "").strip()
    api_key = str(settings.get("ai_api_key") or "").strip()
    timeout = min(30.0, float(settings.get("ai_timeout") or 45))
    try:
        endpoint = _endpoint(base_url)
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": "只回复两个字：可用"},
                {"role": "user", "content": "连通性测试"},
            ],
            "max_tokens": 16,
            "temperature": 0,
            "stream": False,
        }
        data = _post(endpoint, payload, api_key, timeout)
        text = ""
        if data.get("choices"):
            text = str(data["choices"][0].get("message", {}).get("content") or "").strip()
        return {"ok": True, "message": f"连通正常，模型响应: {text[:40] or '(空)'}", "model": data.get("model", model)}
    except AIError as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"连接失败: {exc}"}


__all__ = ["enrich", "test_connection", "build_messages", "SYSTEM_PROMPT", "AIError"]
