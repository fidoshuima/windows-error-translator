"""分析引擎：把抽出来的信号组装成一份"人话"结论。

一次分析的流水线
----------------
    原始输入
      → extract()            抽信号（错误码/名称/事件ID/模块/中文文案）
      → KnowledgeBase 反查    代码 token 精确命中
      → 关键词/标签二次加权    症状描述补强，或代码缺失时兜底
      → 组装 verdict          一句话结论 + 严重度 + 依据 + 原因 + 步骤
      → 附加诊断              嫌疑驱动、转储参数、输入类型提示
      → （可选）AI 复述        离线引擎永远是主输出，AI 只做语气与补充

这个顺序决定了软件的性质：**断网、没配 API Key 也照样能用**，
AI 是加分项而不是开关。
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from . import extractors
from . import paths
from .knowledge import KnowledgeBase, get_kb

DATA_DIR = paths.data_dir()
_TIPS_PATH = DATA_DIR / "kb_tips.json"

# 置信度阶梯：得分 → 置信度
_CONFIDENCE_STEPS = ((20, 0.98), (13, 0.93), (9, 0.86), (6, 0.74), (4, 0.6), (2, 0.42))

_BOOT_WORDS = ("开机", "进不去", "无法启动", "卡在", "logo", "恢复环境", "引导", "boot", "蓝屏循环")
_UPDATE_WORDS = ("更新", "update", "补丁", "kb", "升级失败")
_CHRONIC_WORDS = ("反复", "多次", "经常", "每次", "随机", "时不时", "频繁", "老是")


def _load_tips() -> dict[str, Any]:
    try:
        return json.loads(_TIPS_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"playbooks": {}, "drivers": {"known_noisy": {}, "generic_advice": ""}, "severity_labels": {}}


_TIPS = _load_tips()


def _confidence(score: float) -> float:
    for threshold, value in _CONFIDENCE_STEPS:
        if score >= threshold:
            return value
    return 0.3


def _severity_label(severity: str) -> dict[str, str]:
    labels = _TIPS.get("severity_labels", {})
    return labels.get(severity, {"label": severity, "hint": ""})


# --------------------------------------------------------------------- 主体
class Analyzer:
    def __init__(self, kb: KnowledgeBase | None = None) -> None:
        self.kb = kb or get_kb()
        self.tips = _TIPS

    # ---------------------------------------------------------------- 入口
    def analyze(self, text: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        meta = dict(meta or {})
        extraction = extractors.extract(text)

        if extraction.input_kind == "text" and meta.get("input_kind"):
            extraction.input_kind = str(meta["input_kind"])
        extraction.meta.update({k: v for k, v in meta.items() if k not in extraction.meta})

        code_scores = self.kb.lookup_tokens(extraction.tokens)
        phrase_scores = self.kb.substring_scores(extraction.text)
        module_scores = self.kb.lookup_tokens(
            [f"name:{m.upper()}" for m in extraction.modules]
        )
        keyword_scores = self.kb.keyword_scores(extraction.text)
        tag_scores = self.kb.tag_scores(extraction.text)

        # 代码命中为主，关键词只做加成（不能盖过精确代码）
        combined: dict[str, float] = {}
        for eid, score in code_scores.items():
            combined[eid] = combined.get(eid, 0) + score
        # 整句短语：字形不同但语义完全一致的报错（如 "You must install .NET ..."）
        for eid, score in phrase_scores.items():
            combined[eid] = combined.get(eid, 0) + score
        # 模块名（缺 VCRUNTIME140.dll 这类，输入里根本没有错误码）
        for eid, score in module_scores.items():
            combined[eid] = combined.get(eid, 0) + score * 0.9
        for eid, score in keyword_scores.items():
            combined[eid] = combined.get(eid, 0) + score * 0.8
        for eid, score in tag_scores.items():
            combined[eid] = combined.get(eid, 0) + score * 0.25
        combined = {eid: score for eid, score in combined.items() if eid in self.kb.by_id}

        # 蓝屏停止码由 bsod 库拥有解释权：同一个 0x0A 不要被 Win32 码 10 抢走
        for eid in combined:
            if self.kb.by_id[eid]["category"] == "bsod":
                combined[eid] += 1.5

        # 标题相关性：条目标题里那段英文/错误码，如果原样出现在输入里，说明更贴题。
        # 例：输入 "Unhandled Exception: EXCEPTION_ACCESS_VIOLATION reading address 0x0"，
        # 专门的 ACCESS_VIOLATION 条目应当压过泛泛的 LowLevelFatalError 条目。
        haystack = extraction.text.lower()
        for eid in combined:
            title = str(self.kb.by_id[eid].get("title", "")).lower()
            # 取标题里最长的一段"含字母或下划线"的片段做比对，避免中文通用词误伤
            for chunk in re.findall(r"[a-z0-9_\.\-]{6,}", title):
                if chunk in haystack:
                    combined[eid] += 6 if len(chunk) >= 12 else 3
                    break

        # 只有裸数字、没有十六进制/名称/模块时，事件日志条目要降权：
        # 用户单贴一个 "19"，他想问的是 Win32 的 ERROR_WRITE_PROTECT，
        # 而不是「WindowsUpdateClient 事件 19：更新安装成功」。
        strong_signal = bool(
            [s for s in extraction.signals if s.kind in ("hex", "bare-hex", "name", "macro")]
        ) or bool(extraction.modules)
        if not strong_signal:
            for eid in list(combined):
                if self.kb.by_id[eid]["category"] == "event":
                    combined[eid] *= 0.55

        # 引擎/启动器标记存在时，不允许"只靠关键词"的匹配下结论。
        # 反例：用户贴 "EasyAntiCheat 启动失败"，关键词"启动失败"会撞到一条
        # PROCESS1_INITIALIZATION_FAILED 的蓝屏条目，得出风马牛不相及的结论。
        # 这种输入应该走手册，而不是硬凑一个条目。
        has_marker = any(s.kind == "marker" for s in extraction.signals)
        if has_marker and combined:
            best_id = max(combined.items(), key=lambda kv: kv[1])[0]
            precise = (
                code_scores.get(best_id, 0) > 0
                or module_scores.get(best_id, 0) > 0
                or phrase_scores.get(best_id, 0) > 0
            )
            if not precise:
                combined = {}

        ranked = sorted(combined.items(), key=lambda kv: (-kv[1], kv[0]))
        has_code_hit = bool(code_scores) or bool(module_scores)

        verdict_entry: dict[str, Any] | None = None
        kind = "generic"
        if ranked:
            best_id, best_score = ranked[0]
            threshold = 3.0 if has_code_hit else 4.0
            precise = code_scores.get(best_id, 0) > 0 or module_scores.get(best_id, 0) > 0
            if precise or best_score >= threshold:
                verdict_entry = self.kb.by_id[best_id]
                kind = "matched" if precise else "symptom"

        related: list[dict[str, Any]] = []
        if ranked:
            for eid, score in ranked[1:5]:
                entry = self.kb.by_id[eid]
                if verdict_entry and entry["id"] == verdict_entry["id"]:
                    continue
                related.append(
                    {
                        "id": entry["id"],
                        "title": entry["title"],
                        "plain": entry["plain"],
                        "severity": entry["severity"],
                        "category": entry["category"],
                        "score": round(score, 1),
                    }
                )

        top_score = ranked[0][1] if ranked else 0.0
        if verdict_entry is not None:
            confidence = _confidence(top_score)
        elif kind == "symptom":
            confidence = min(_confidence(top_score), 0.62)

        playbook_key = self._pick_playbook(extraction, verdict_entry)
        playbook = self.tips.get("playbooks", {}).get(playbook_key, {})

        # 没有任何条目命中时，先看是不是能凭「模块名」直接给结论：
        # 用户贴一句 "nvlddmkm.sys 蓝屏"，最该得到的是"显卡驱动崩了"，而不是"没收录"。
        driver_hit = None if verdict_entry else self._driver_hit(extraction)
        if verdict_entry is None:
            if driver_hit:
                kind = "driver"
                confidence = 0.72
            elif playbook_key != "generic_unknown":
                kind = "playbook"
                confidence = 0.5
            else:
                kind = "generic"
                confidence = 0.15

        if verdict_entry is not None:
            verdict = self._build_verdict(kind, verdict_entry, playbook, confidence, top_score)
            causes = verdict_entry["causes"]
            fixes = verdict_entry["fixes"]
        elif kind == "driver" and driver_hit:
            verdict = self._driver_verdict(driver_hit)
            causes, fixes = verdict.pop("_causes"), verdict.pop("_fixes")
        else:
            verdict = self._build_verdict(kind, None, playbook, confidence, top_score)
            causes = playbook.get("causes", [])
            fixes = playbook.get("fixes", [])

        result: dict[str, Any] = {
            "ok": True,
            "kind": kind,
            "verdict": verdict,
            "causes": causes,
            "fixes": fixes,
            "codes": self._matched_codes(extraction, verdict_entry),
            "signals": [s.to_dict() for s in extraction.signals],
            "related": related,
            "extraction": extraction.to_dict(),
            "diagnostics": self._diagnostics(extraction, verdict_entry),
            "extra_playbook": self._extra_playbook(playbook_key, playbook, verdict_entry),
            "kb_stats": self.kb.stats(),
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "engine": "offline",
        }
        result["report_markdown"] = to_markdown(result)
        return result

    # ---------------------------------------------------------------- 组装
    def _driver_hit(self, extraction: extractors.Extraction) -> tuple[str, str] | None:
        """输入里出现了已知的高故障率驱动名吗？"""
        noisy: dict[str, str] = self.tips.get("drivers", {}).get("known_noisy", {})
        modules: list[str] = list(extraction.meta.get("driver_hints") or []) + extraction.modules
        for module in modules:
            key = module.lower()
            if key in noisy:
                return module, noisy[key]
        return None

    def _driver_verdict(self, hit: tuple[str, str]) -> dict[str, Any]:
        module, description = hit
        label = _severity_label("high")
        first_sentence = description.split("。")[0].strip()
        return {
            "title": f"嫌疑驱动：{module}",
            "plain": first_sentence + "。",
            "meaning": description + " " + self.tips.get("drivers", {}).get("generic_advice", ""),
            "severity": "high",
            "severity_label": label["label"],
            "severity_hint": label["hint"],
            "category": "hardware",
            "confidence": 0.72,
            "score": 0.0,
            "matched_entry": None,
            "note": "输入里没有可识别的错误码，这是凭驱动名给出的判断。",
            "_causes": [
                "该驱动版本与当前系统不匹配",
                "驱动自身存在缺陷（这类驱动在对应硬件上蓝屏率高）",
                "硬件过热或供电不稳，把驱动拖垮",
                "与其他软件的内核组件（杀软、灯控、监控工具）冲突",
            ],
            "_fixes": [
                {
                    "title": "用官方工具彻底卸载这个驱动",
                    "detail": "不要只在设备管理器里点卸载。显卡用 DDU，网卡/芯片组用厂商清理工具，"
                    "卸载后重启再装官方 WHQL 版本。",
                },
                {
                    "title": "装厂商官网的稳定版，而不是最新版",
                    "detail": "很多高蓝屏率驱动的老版本反而更稳。笔记本优先用整机厂商提供的版本。",
                },
                {
                    "title": "排除过热与供电",
                    "detail": "清理灰尘、确认辅助供电插好、取消一切超频。硬件不稳会放大驱动缺陷。",
                },
                {
                    "title": "还有别的内核监控软件就先卸掉",
                    "detail": "灯控、风扇控制、硬件监控、超频工具都会装内核驱动，与显卡/网卡驱动抢占同一层。",
                },
                {
                    "title": "如果还复现，开驱动验证器抓现行",
                    "detail": "它会让违规驱动在第一时间蓝屏并留下记录，查完记得关。",
                    "cmd": "verifier /standard /all",
                },
            ],
        }

    def _build_verdict(
        self,
        kind: str,
        entry: dict[str, Any] | None,
        playbook: dict[str, Any],
        confidence: float,
        score: float,
    ) -> dict[str, Any]:
        if entry is None:
            return {
                "title": playbook.get("title", "未识别的错误"),
                "plain": playbook.get("plain", "没有从这个输入里找到可识别的错误码。"),
                "meaning": playbook.get("meaning", ""),
                "severity": "medium",
                "severity_label": _severity_label("medium")["label"],
                "severity_hint": _severity_label("medium")["hint"],
                "category": "generic",
                "confidence": confidence,
                "score": round(score, 1),
                "matched_entry": None,
            }

        label = _severity_label(entry["severity"])
        return {
            "title": entry["title"],
            "plain": entry["plain"],
            "meaning": entry["meaning"],
            "severity": entry["severity"],
            "severity_label": label["label"],
            "severity_hint": label["hint"],
            "category": entry["category"],
            "confidence": confidence,
            "score": round(score, 1),
            "matched_entry": {
                "id": entry["id"],
                "codes": entry["codes"],
                "tags": entry["tags"],
                "source": entry.get("source", ""),
            },
            "note": "这是根据症状描述推测的，不是精确命中错误码。" if kind == "symptom" else "",
        }

    def _matched_codes(self, extraction: extractors.Extraction, entry: dict[str, Any] | None) -> list[str]:
        """说明「哪几个信号把结论定下来的」，让用户能自己复核。"""
        if not entry:
            return [s.raw for s in extraction.signals[:6]]
        from .knowledge import code_tokens

        entry_tokens: set[str] = set()
        for code in entry["codes"]:
            entry_tokens |= code_tokens(code)
        entry_tokens |= code_tokens(entry["title"])

        hits: list[str] = []
        for sig in extraction.signals:
            if set(code_tokens(sig.value)) & entry_tokens:
                if sig.raw not in hits:
                    hits.append(sig.raw)
        return hits[:8]

    def _pick_playbook(
        self, extraction: extractors.Extraction, entry: dict[str, Any] | None
    ) -> str:
        # 应用/游戏优先判定：这类报错的关键词和系统报错完全不重叠，
        # 用同一套"蓝屏取证"手册去回答"游戏闪退"是答非所问。
        game_key = self._game_playbook(extraction, entry)
        if game_key:
            return game_key

        text = extraction.text.lower()
        if extraction.input_kind == "dump" or (entry and entry.get("category") == "bsod"):
            return "bsod_first_aid"
        if any(word in text for word in _BOOT_WORDS):
            return "boot_loop"
        if any(word in text for word in _UPDATE_WORDS):
            return "update_failed"
        if any(word in text for word in _CHRONIC_WORDS):
            return "hardware_suspect"
        if entry and entry.get("category") == "hardware":
            return "hardware_suspect"
        return "generic_unknown"

    def _game_playbook(
        self, extraction: extractors.Extraction, entry: dict[str, Any] | None
    ) -> str | None:
        """判断这段输入是不是"软件/游戏"语境，返回对应手册 key。"""
        text = extraction.text.lower()
        category = (entry or {}).get("category", "")
        origins = {s.origin for s in extraction.signals if s.kind == "marker"}

        # 0) 先看标记的语义来源（这是最可靠的信号，不依赖具体措辞）
        if origins & {"反作弊组件", "Steam 启动错误", "Steam 接口错误", "Steam 平台相关", "Epic 平台相关"}:
            return "game_anticheat"
        if origins & {".NET 运行时缺失", "游戏运行库缺失"}:
            return "app_crash"
        if origins & {"虚幻引擎致命错误", "引擎未处理访问违例", "Unity 主模块", "Unity 崩溃"}:
            return "game_crash"

        # 1) 反作弊 / 启动器
        if (category == "game" and entry and "反作弊" in entry.get("title", "")) or any(
            word in text for word in ("反作弊", "easyanticheat", "battleye", "eac", "vanguard", "启动器")
        ):
            return "game_anticheat"

        # 2) 引擎崩溃标记
        markers = {s.raw.lower() for s in extraction.signals if s.kind == "marker"}
        if markers & {
            "lowlevelfatalerror",
            "fatal error!",
            "crash!!!",
            "unityplayer.dll",
            "unhandled exception: exception_access_violation",
        }:
            return "game_crash"

        # 3) 黑屏但有声音
        if any(word in text for word in ("黑屏", "有声音", "没画面", "花屏", "闪屏")):
            return "game_black_screen"

        # 4) 游戏语境 + 崩溃/闪退
        game_words = ("游戏", "闪退", "进游戏", "开局", "掉帧", "卡加载", "登录", "对战", "客户端")
        if any(word in text for word in game_words):
            if any(word in text for word in ("闪退", "崩溃", "打不开", "启动", "报错")):
                return "game_crash"

        # 5) 引擎/图形库条目命中
        if category in ("game", "gfx"):
            return "game_crash"

        # 6) 普通软件崩溃：.NET 异常、或命中 appcrash/dotnet 条目
        if category in ("appcrash", "dotnet", "runtime", "installer") or {
            s.kind for s in extraction.signals
        } & {"dotnet"}:
            return "app_crash"

        # 7) WER 报告：只有"故障模块"没有错误码时，也走应用崩溃手册
        if extraction.meta.get("faulting_app") or extraction.meta.get("faulting_module"):
            return "app_crash"

        return None

    def _extra_playbook(
        self, key: str, playbook: dict[str, Any], entry: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        """主结论之外再挂一份通用手册，但避免和主结论重复。"""
        if not entry or not playbook:
            return None
        if key == "generic_unknown":
            return None
        return {
            "key": key,
            "title": playbook.get("title", ""),
            "plain": playbook.get("plain", ""),
            "fixes": playbook.get("fixes", [])[:3],
        }

    def _diagnostics(
        self, extraction: extractors.Extraction, entry: dict[str, Any] | None
    ) -> list[dict[str, str]]:
        notes: list[dict[str, str]] = []
        noisy: dict[str, str] = self.tips.get("drivers", {}).get("known_noisy", {})

        # 1) 转储头里读到的硬信息
        dump = extraction.meta.get("dump") or {}
        if dump:
            if dump.get("bugcheck"):
                notes.append(
                    {
                        "level": "info",
                        "title": "从转储文件读到了停止码",
                        "text": f"{dump['bugcheck']}，参数 {', '.join(dump.get('parameters', []))}。"
                        "这是内核崩溃现场的第一手信息，比截图准确。",
                    }
                )
            if dump.get("format") and dump["format"] != "unknown":
                notes.append(
                    {
                        "level": "muted",
                        "title": "转储格式",
                        "text": f"{dump['format']}，CPU {dump.get('processors', '?')} 个，版本 {dump.get('version', '?')}。",
                    }
                )

        # 2) 嫌疑驱动
        modules: list[str] = list(extraction.meta.get("driver_hints") or []) + extraction.modules
        seen: set[str] = set()
        for module in modules:
            low = module.lower()
            if low in seen:
                continue
            seen.add(low)
            if low in noisy:
                notes.append({"level": "warn", "title": f"嫌疑驱动 {module}", "text": noisy[low]})
            if len([n for n in notes if n["level"] == "warn"]) >= 3:
                break
        if modules and not any(n["level"] == "warn" for n in notes):
            advice = self.tips.get("drivers", {}).get("generic_advice", "")
            if advice:
                notes.append(
                    {
                        "level": "info",
                        "title": f"输入里出现了 {len(modules)} 个模块",
                        "text": advice + f" 这次出现的是: {', '.join(modules[:6])}。",
                    }
                )

        # 3) 没有错误码时的提醒
        if not extraction.signals:
            notes.append(
                {
                    "level": "warn",
                    "title": "没有找到错误码",
                    "text": "这段文字里没有可识别的错误码。Windows 的报错框通常会在「详细信息」或事件查看器里给出完整数值，拿到那个才能精确定位。",
                }
            )

        # 4) 输入被截断
        if len(extraction.text) >= extractors.MAX_INPUT_CHARS:
            notes.append(
                {
                    "level": "muted",
                    "title": "输入过长已截断",
                    "text": f"只分析了前 {extractors.MAX_INPUT_CHARS} 个字符，通常足够了。",
                }
            )
        return notes


# ------------------------------------------------------------------ 报告导出
def to_markdown(result: dict[str, Any], system_info: dict[str, Any] | None = None) -> str:
    verdict = result.get("verdict", {})
    lines: list[str] = []
    lines.append(f"# {verdict.get('title', '分析结果')}")
    lines.append("")
    lines.append(f"> **结论**：{verdict.get('plain', '')}")
    lines.append("")
    meta_bits = [
        f"严重度：{verdict.get('severity_label', '')}",
        f"置信度：{int(float(verdict.get('confidence', 0)) * 100)}%",
        f"分类：{verdict.get('category', '')}",
        f"时间：{result.get('generated_at', '')}",
    ]
    lines.append("| " + " | ".join(meta_bits) + " |")
    lines.append("|" + "---|" * len(meta_bits))
    lines.append("")

    if result.get("codes"):
        lines.append("**命中的错误码**：" + "、".join(f"`{c}`" for c in result["codes"]))
        lines.append("")

    meaning = verdict.get("meaning")
    if meaning:
        lines.append("## 它是怎么发生的")
        lines.append("")
        lines.append(meaning)
        lines.append("")

    causes = result.get("causes") or []
    if causes:
        lines.append("## 可能的原因")
        lines.append("")
        for cause in causes:
            lines.append(f"- {cause}")
        lines.append("")

    fixes = result.get("fixes") or []
    if fixes:
        lines.append("## 怎么修")
        lines.append("")
        for i, fix in enumerate(fixes, 1):
            title = fix.get("title", "")
            detail = fix.get("detail", "")
            cmd = fix.get("cmd", "")
            lines.append(f"**{i}. {title}**")
            if detail:
                lines.append(f"{detail}")
            if cmd:
                lines.append("")
                lines.append("```powershell")
                lines.append(cmd)
                lines.append("```")
            lines.append("")

    extra = result.get("extra_playbook")
    if extra and extra.get("fixes"):
        lines.append(f"## 延伸排查：{extra.get('title', '')}")
        lines.append("")
        for fix in extra["fixes"]:
            lines.append(f"- **{fix.get('title', '')}** {fix.get('detail', '')}")
            if fix.get("cmd"):
                lines.append(f"  `{fix['cmd']}`")
        lines.append("")

    diagnostics = result.get("diagnostics") or []
    if diagnostics:
        lines.append("## 本次识别依据")
        lines.append("")
        for note in diagnostics:
            lines.append(f"- **{note.get('title', '')}** {note.get('text', '')}")
        lines.append("")

    related = result.get("related") or []
    if related:
        lines.append("## 相关条目")
        lines.append("")
        for item in related:
            lines.append(f"- `{item['title']}`：{item['plain']}")
        lines.append("")

    if system_info:
        lines.append("## 本机环境")
        lines.append("")
        for key, value in system_info.items():
            if isinstance(value, (str, int, float)):
                lines.append(f"- {key}：{value}")
        lines.append("")

    lines.append("---")
    lines.append("由 **Windows报错人话翻译器** 生成 · 开发者 fidoshuima · MIT License")
    return "\n".join(lines)


_analyzer: Analyzer | None = None


def get_analyzer(reload: bool = False) -> Analyzer:
    global _analyzer
    if _analyzer is None or reload:
        _analyzer = Analyzer(get_kb(reload=reload))
    return _analyzer


__all__ = ["Analyzer", "get_analyzer", "to_markdown"]
