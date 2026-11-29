"""输入采集：从自由文本、日志、崩溃转储、WER 报告里把真正的错误信号揪出来。

用户的输入通常长这样：

    "开机就蓝屏，STOP: 0x0000000A (0x0000000000000008, 0x0000000000000002, ...)"
    "安装失败 0x80070103"
    "应用程序错误 事件 1000，出问题的模块 nvlddmkm.sys"
    "系统找不到指定的文件。(0x80070002)"

我们不去"读懂"整段话，而是先抽结构化信号（错误码 / bug check 名 / 事件 ID /
模块名 / 厂商文案），再交给知识库做反查。抽取得越准，后面越不需要猜。
"""

from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# --------------------------------------------------------------------- 正则
HEX_RE = re.compile(r"(?<![0-9A-Za-z_])0[xX]([0-9a-fA-F]{1,16})(?![0-9A-Za-z_])")
# 用户常常只贴 8 位未加前缀的 HRESULT/Win32 码，如 80070005
BARE_HEX_RE = re.compile(r"(?<![0-9A-Za-z_])([0-9a-fA-F]{8})(?![0-9A-Za-z_])")
# 全大写下划线串：bug check 名、宏名。
# 注意 [A-Z][A-Z0-9]{2,} 而不是 {3,}：BAD_POOL_HEADER / DPC_WATCHDOG_VIOLATION /
# USB_xxx 这类三字母开头的高频名称必须能命中。
BIG_NAME_RE = re.compile(r"\b([A-Z][A-Z0-9]{2,}(?:_[A-Z0-9]+){1,6})\b")
MACRO_RE = re.compile(r"\b(ERROR_[A-Z0-9_]{3,40}|STATUS_[A-Z0-9_]{3,40}|E_[A-Z0-9_]{3,30})\b")
EVENT_ID_RE = re.compile(
    r"(?:事件\s*(?:ID|编号|代码)?|Event\s*(?:ID|#)?|EventID)\s*[:：=#]?\s*(\d{1,6})", re.I
)
# "Display 4101" / "nvlddmkm 13" 这类「提供者 + 数字」写法，事件日志里极常见。
# 限定提供者至少 4 个字母、数字最多 5 位，避免把 "Windows 11" 之类当事件 ID 乱认。
PROVIDER_ID_RE = re.compile(r"\b([A-Za-z][A-Za-z\-]{3,24})\s+(\d{1,5})\b")
ERRNO_RE = re.compile(
    r"(?:错误\s*(?:代码|码|编号)?|错误码|代码|返回码|code|error|errno)\s*[:：=#]?\s*(\d{1,6})",
    re.I,
)
STOP_RE = re.compile(r"\bSTOP\s*[:：]\s*(0[xX][0-9a-fA-F]+)", re.I)
BUGCHECK_RE = re.compile(r"\bBUG\s*CHECK\s*(?:CODE)?\s*[:：=]?\s*(0[xX][0-9a-fA-F]+)", re.I)
MODULE_RE = re.compile(r"\b([A-Za-z0-9_\-\.]{2,64}\.(?:sys|dll|exe|ocx|cpl))\b", re.I)
PATH_RE = re.compile(r"[A-Za-z]:\\[^\r\n\t\"'<>|]{2,240}")
FAULTING_RE = re.compile(
    r"(?:Faulting module name|故障模块名称|出问题的模块|Faulting application name|"
    r"故障应用程序名称|Image Name|映像名称)\s*[:：]\s*([^\r\n]{1,120})",
    re.I,
)
EXCEPTION_CODE_RE = re.compile(r"(?:Exception code|异常代码)\s*[:：]\s*(0[xX][0-9a-fA-F]+)", re.I)
BUCKET_RE = re.compile(r"(?:Bucket|存储桶)\s*[:：]?\s*([A-Za-z0-9_\-\.]{3,80})", re.I)

# ---------------------------------------------------------------- 应用 / 游戏
# 引擎标记：这些串一出现，基本就能确定是游戏引擎崩了，而不是系统坏了。
ENGINE_MARKERS = [
    (re.compile(r"LowLevelFatalError", re.I), "虚幻引擎致命错误", "engine"),
    (re.compile(r"Unhandled Exception:\s*EXCEPTION_ACCESS_VIOLATION", re.I), "引擎未处理访问违例", "engine"),
    (re.compile(r"\bFatal error!", re.I), "引擎致命错误", "engine"),
    (re.compile(r"\bUE[45]?-", re.I), "虚幻引擎版本标记", "engine"),
    (re.compile(r"Assertion failed", re.I), "引擎断言失败", "engine"),
    (re.compile(r"Ensure condition failed", re.I), "引擎断言失败", "engine"),
    (re.compile(r"Shader compilation failed|Failed to compile shader", re.I), "着色器编译失败", "gfx"),
    (re.compile(r"UnityPlayer\.dll", re.I), "Unity 主模块", "engine"),
    (re.compile(r"Crash!!!|Unity crash handler", re.I), "Unity 崩溃", "engine"),
    (re.compile(r"Initialize engine version", re.I), "Unity 引擎初始化", "engine"),
    (re.compile(r"GfxDevice: creating device failed", re.I), "Unity 图形设备创建失败", "gfx"),
    (re.compile(r"il2cpp", re.I), "Unity il2cpp 运行时", "engine"),
    (re.compile(r"XINPUT1_3\.dll|d3dx9_\d+\.dll|PhysXLoader\.dll|d3dcompiler_\d+\.dll", re.I), "游戏运行库缺失", "runtime"),
    (re.compile(r"EasyAntiCheat|BattlEye|\bEAC\b|Vanguard", re.I), "反作弊组件", "launcher"),
    (re.compile(r"Application load error", re.I), "Steam 启动错误", "launcher"),
    (re.compile(r"Steam Error|SteamAPI", re.I), "Steam 接口错误", "launcher"),
    # 用户常说"Steam 点开始没反应"这种只有平台名的话，也要能路由到启动器手册
    (re.compile(r"\bsteam\b", re.I), "Steam 平台相关", "launcher"),
    (re.compile(r"\bepic\s*(?:games|启动器)?\b", re.I), "Epic 平台相关", "launcher"),
    # .NET 运行时缺失时给的是整句英文，没有错误码，必须靠文案识别
    (
        re.compile(
            r"(?:You must install|To run this application, you must install)\s+\.?NET"
            r"|\.NET Desktop Runtime"
            r"|requires the \.NET Framework"
            r"|Microsoft\.(?:NETCore|WindowsDesktop)\.App"
            r"|hostfxr\.dll|hostpolicy\.dll",
            re.I,
        ),
        ".NET 运行时缺失",
        "runtime",
    ),
]

# 图形 API 错误名（DXGI / D3D / Vulkan / OpenGL）
GFX_NAME_RE = re.compile(
    r"\b(DXGI_ERROR_[A-Z0-9_]{4,40}|D3DERR_[A-Z0-9_]{4,40}|D3D1[12]_ERROR[A-Z0-9_]*"
    r"|VK_ERROR_[A-Z0-9_]{4,40}|GL_[A-Z0-9_]{4,40})\b"
)

# .NET 异常类型
DOTNET_EXC_RE = re.compile(
    r"\b(System\.[A-Za-z]+(?:\.[A-Za-z]+)*Exception|COMException|SEHException"
    r"|TargetInvocationException|TypeInitializationException)\b"
)

# "Faulting application / module" 是 WER 报告里最有用的两个字段
FAULTING_APP_RE = re.compile(
    r"(?:Faulting application name|故障应用程序名称)\s*[:：]\s*([^\r\n,]{1,120})", re.I
)
FAULTING_MODULE_RE = re.compile(
    r"(?:Faulting module name|故障模块名称)\s*[:：]\s*([^\r\n,]{1,120})", re.I
)
FAULTING_OFFSET_RE = re.compile(
    r"(?:Fault offset|错误偏移量)\s*[:：]?\s*(0[xX][0-9a-fA-F]+)", re.I
)

# 中文系统错误文案 → 知识库关键词补强（Windows 中文版的 SetLastError 文案）
ZH_PHRASES = {
    "拒绝访问": ["权限", "拒绝访问"],
    "系统找不到指定的文件": ["找不到文件", "路径不存在"],
    "系统找不到指定的路径": ["找不到文件", "路径不存在"],
    "另一个程序正在使用此文件": ["占用", "文件被占用"],
    "进程无法访问": ["占用", "文件被占用"],
    "磁盘空间不足": ["磁盘空间"],
    "参数错误": ["参数"],
    "文件名或扩展名太长": ["路径过长"],
    "找不到指定的模块": ["缺少dll", "缺少运行库"],
    "找不到指定的程序": ["缺少dll"],
    "文件已存在": ["文件已存在"],
    "目录名称无效": ["路径无效"],
    "此操作要求提升": ["管理员权限"],
    "连接被拒绝": ["网络", "端口"],
    "设备未就绪": ["硬件", "设备"],
    "连到系统上的设备没有发挥作用": ["硬件", "设备"],
    "内存不足": ["内存"],
    "页面文件太小": ["虚拟内存", "页面文件"],
    "驱动程序无法加载": ["驱动"],
    "系统资源不足": ["资源耗尽"],
    "无法启动服务": ["服务启动失败"],
    "服务没有及时响应": ["服务超时"],
    "数据错误(循环冗余检查)": ["坏道", "硬盘"],
    "磁盘结构损坏且无法读取": ["坏道", "分区表"],
    "函数不正确": ["参数", "损坏"],
    "灾难性故障": ["E_FAIL", "程序内部错误"],
}

MAX_INPUT_CHARS = 200_000


@dataclass
class Signal:
    """一个被抽出来的信号。"""

    kind: str          # hex | bare-hex | name | macro | event | errno | module | path | phrase
    raw: str
    value: str         # 归一化后参与匹配的写法
    origin: str = ""   # 来自哪个字段，用于在 UI 上解释依据
    weight: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "raw": self.raw,
            "value": self.value,
            "origin": self.origin,
            "weight": self.weight,
        }


@dataclass
class Extraction:
    text: str = ""
    signals: list[Signal] = field(default_factory=list)
    modules: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    phrases: list[str] = field(default_factory=list)
    input_kind: str = "text"       # text | dump | wer | log | evtx
    meta: dict[str, Any] = field(default_factory=dict)

    # ---- 派生视图
    @property
    def tokens(self) -> list[str]:
        from .knowledge import code_tokens

        out: list[str] = []
        seen: set[str] = set()
        for sig in self.signals:
            for token in code_tokens(sig.value):
                if token not in seen:
                    seen.add(token)
                    out.append(token)
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_kind": self.input_kind,
            "signals": [s.to_dict() for s in self.signals],
            "modules": self.modules[:20],
            "paths": self.paths[:10],
            "phrases": self.phrases[:10],
            "meta": self.meta,
            "char_count": len(self.text),
        }


# ----------------------------------------------------------------- 文本抽取
def extract(text: str) -> Extraction:
    """从任意文本里抽取错误信号。"""
    result = Extraction(text=text[:MAX_INPUT_CHARS])
    body = result.text
    if not body.strip():
        return result

    seen: set[tuple[str, str]] = set()

    def push(kind: str, raw: str, value: str, origin: str, weight: float = 1.0) -> None:
        key = (kind, value.lower())
        if key in seen:
            return
        # 0x00000000 是空指针地址，不是错误码。
        # 游戏崩溃日志里 "reading address 0x00000000" 满地都是，
        # 如果当成代码去查，会命中 Win32 的 0（ERROR_SUCCESS），得出"操作成功"这种荒谬结论。
        if kind in ("hex", "bare-hex"):
            try:
                if int(str(value).lower().removeprefix("0x"), 16) == 0:
                    return
            except ValueError:
                pass
        seen.add(key)
        result.signals.append(Signal(kind, raw, value, origin, weight))

    # 1) STOP / BUG CHECK 语境里的码优先级最高
    for regex, origin in ((STOP_RE, "STOP 代码"), (BUGCHECK_RE, "BUG CHECK 代码")):
        for match in regex.finditer(body):
            push("hex", match.group(0), match.group(1), origin, 1.6)

    # 2) 通用十六进制
    for match in HEX_RE.finditer(body):
        push("hex", match.group(0), "0x" + match.group(1), "十六进制错误码")

    # 3) 未带 0x 的 8 位码（80070005 / c0000005）
    for match in BARE_HEX_RE.finditer(body):
        token = match.group(1)
        if re.search(r"[a-fA-F]", token):
            push("bare-hex", token, "0x" + token, "省略 0x 的错误码", 0.9)

    # 4) bug check 名与宏名
    for match in BIG_NAME_RE.finditer(body):
        push("name", match.group(1), match.group(1), "停止代码名称")
    for match in MACRO_RE.finditer(body):
        push("macro", match.group(1), match.group(1), "系统错误宏")

    # 5) 事件 ID / errno（必须带上下文词，否则裸数字会污染结果）
    for match in EVENT_ID_RE.finditer(body):
        push("event", match.group(0).strip(), match.group(1), "事件日志 ID")
    for match in ERRNO_RE.finditer(body):
        push("errno", match.group(0).strip(), match.group(1), "错误代码")
    for match in PROVIDER_ID_RE.finditer(body):
        push("event", match.group(0).strip(), match.group(2), "事件提供者 + ID", 0.8)

    # 5b) 极短且全是数字的输入：用户就是想把一个裸错误码丢进来问
    stripped = body.strip()
    if re.fullmatch(r"\d{1,6}", stripped):
        push("errno", stripped, stripped, "裸数字错误码", 1.2)

    # 6) 异常代码（WER 报告里常见）
    for match in EXCEPTION_CODE_RE.finditer(body):
        push("hex", match.group(0), match.group(1), "异常代码", 1.4)

    # 7) 模块与路径
    for match in MODULE_RE.finditer(body):
        name = match.group(1)
        low = name.lower()
        if low not in {m.lower() for m in result.modules}:
            result.modules.append(name)
    for match in FAULTING_RE.finditer(body):
        frag = match.group(1).strip()
        for mod in MODULE_RE.finditer(frag):
            if mod.group(1).lower() not in {m.lower() for m in result.modules}:
                result.modules.append(mod.group(1))
        result.meta.setdefault("faulting", frag[:160])
    for match in PATH_RE.finditer(body):
        if match.group(0) not in result.paths:
            result.paths.append(match.group(0))
    for match in BUCKET_RE.finditer(body):
        result.meta.setdefault("bucket", match.group(1))

    # 8) 中文系统文案
    for phrase, keywords in ZH_PHRASES.items():
        if phrase in body:
            result.phrases.append(phrase)
            for kw in keywords:
                push("phrase", phrase, kw, "系统错误文案", 0.8)

    # ---------------------------------------------------------- 应用 / 游戏
    # 9) 引擎标记：命中的字符串本身就是知识库里的 code
    for regex, label, kind in ENGINE_MARKERS:
        match = regex.search(body)
        if match:
            push("marker", match.group(0), match.group(0), label, 1.3)

    # 10) 图形 API 错误名
    for match in GFX_NAME_RE.finditer(body):
        push("gfx", match.group(1), match.group(1), "图形 API 错误名", 1.3)

    # 11) .NET 异常类型
    for match in DOTNET_EXC_RE.finditer(body):
        push("dotnet", match.group(1), match.group(1), ".NET 异常类型", 1.3)

    # 12) WER 报告里的应用名与故障模块（这两个字段能直接定位到"谁崩了"）
    for regex, field in (
        (FAULTING_APP_RE, "faulting_app"),
        (FAULTING_MODULE_RE, "faulting_module"),
    ):
        match = regex.search(body)
        if match:
            value = match.group(1).strip()
            result.meta[field] = value[:120]
            for mod in re.finditer(r"[\w\-\.]{2,64}\.(?:exe|dll|sys)", value, re.I):
                if mod.group(0).lower() not in {m.lower() for m in result.modules}:
                    result.modules.append(mod.group(0))
    for match in FAULTING_OFFSET_RE.finditer(body):
        push("offset", match.group(0), match.group(1), "故障偏移", 0.6)

    result.modules = result.modules[:25]
    result.paths = result.paths[:10]
    return result


# ----------------------------------------------------------------- 文件采集
def decode_bytes(data: bytes) -> str:
    """尽力把二进制/文本解码成人能看的字符串，用于提取信号。"""
    if not data:
        return ""
    for encoding in ("utf-8", "utf-8-sig", "gbk", "utf-16-le", "latin-1"):
        try:
            text = data.decode(encoding)
            if text.count("\x00") > len(text) * 0.05 and encoding != "utf-16-le":
                continue
            return text
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def extract_wide_strings(data: bytes, min_len: int = 6, limit: int = 4000) -> list[str]:
    """从二进制里捞 UTF-16LE 可打印串（转储文件里的模块名都是这种编码）。"""
    pattern = re.compile(rb"(?:[\x20-\x7e]\x00){%d,200}" % min_len)
    out: list[str] = []
    for match in pattern.finditer(data):
        try:
            text = match.group(0).decode("utf-16-le", errors="ignore").strip()
        except Exception:  # noqa: BLE001
            continue
        if text:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def parse_crash_dump(data: bytes) -> dict[str, Any]:
    """解析 Windows 内核转储头（DUMP_HEADER32/64）里的 bug check 信息。

    这是整份转储里唯一不需要调试符号就能拿到的确定信息：
    停止码 + 4 个参数，而参数往往直接指向出问题的地址或驱动对象。
    """
    meta: dict[str, Any] = {}
    if len(data) < 0x60:
        return meta

    signature = data[0x00:0x04]
    valid = data[0x04:0x08]
    meta["signature"] = signature.decode("latin-1", errors="replace")
    meta["valid_dump"] = valid.decode("latin-1", errors="replace")

    is64 = valid == b"DU64"
    is32 = valid == b"DU32"

    if signature == b"MDMP":
        meta["format"] = "minidump(MDMP)"
    elif is64:
        meta["format"] = "kernel-dump-64"
    elif is32:
        meta["format"] = "kernel-dump-32"
    else:
        meta["format"] = "unknown"

    try:
        if is64:
            major, minor, _machine, procs = struct.unpack_from("<HHII", data, 0x08)
            meta["version"] = f"{major}.{minor}"
            meta["processors"] = procs
            bugcheck = struct.unpack_from("<I", data, 0x38)[0]
            params = list(struct.unpack_from("<4Q", data, 0x40))
        elif is32:
            major, minor, _machine, procs = struct.unpack_from("<HHII", data, 0x08)
            meta["version"] = f"{major}.{minor}"
            meta["processors"] = procs
            bugcheck = struct.unpack_from("<I", data, 0x28)[0]
            params = list(struct.unpack_from("<4I", data, 0x2C))
        else:
            bugcheck = 0
            params = []
    except (struct.error, IndexError):
        return meta

    if bugcheck:
        meta["bugcheck"] = f"0x{bugcheck:08X}"
        meta["bugcheck_raw"] = bugcheck
        meta["parameters"] = [f"0x{p:X}" for p in params]
        # 参数里出现的可能是内核地址，把最高位标记出来
        meta["param_traits"] = [
            "内核地址" if p >= 0xFFFF800000000000 else "" for p in params
        ]
    return meta


def extract_text_from_file(data: bytes, filename: str) -> tuple[str, dict[str, Any]]:
    """把任意拖进来的文件变成「一段可供抽取的文本 + 结构化元信息」。"""
    suffix = Path(filename).suffix.lower()
    meta: dict[str, Any] = {"filename": os.path.basename(filename), "size": len(data)}

    if suffix in (".dmp", ".mdmp", ".hdmp"):
        dump_meta = parse_crash_dump(data)
        meta.update({"input_kind": "dump", "dump": dump_meta})
        lines = [f"崩溃转储文件: {filename}"]
        if dump_meta.get("bugcheck"):
            lines.append(f"BUG CHECK CODE: {dump_meta['bugcheck']}")
            lines.append(f"STOP: {dump_meta['bugcheck']}")
        if dump_meta.get("parameters"):
            lines.append("参数: " + ", ".join(dump_meta["parameters"]))
        if dump_meta.get("format"):
            lines.append(f"转储格式: {dump_meta['format']}")
        # 转储里含加载模块清单，捞出 .sys 名作为嫌疑驱动线索
        wide = extract_wide_strings(data, min_len=6)
        drivers: list[str] = []
        for text in wide:
            for mod in re.findall(r"[A-Za-z0-9_\-\.]{3,64}\.(?:sys|dll)", text):
                low = mod.lower()
                if low not in {d.lower() for d in drivers}:
                    drivers.append(mod)
            if len(drivers) >= 25:
                break
        if drivers:
            meta["driver_hints"] = drivers[:25]
            lines.append("转储内出现的模块: " + ", ".join(drivers[:15]))
        return "\n".join(lines), meta

    if suffix == ".evtx":
        meta["input_kind"] = "evtx"
        # 二进制 XML：捞 UTF-16 串，再把事件 ID 附近的数字交给抽取器
        wide = " ".join(extract_wide_strings(data, min_len=4, limit=8000))
        numbers = re.findall(r"\b(?:事件\s*|Event\s*ID\s*)?(\d{1,5})\b", wide)
        head = f"事件日志文件: {filename}\n" + " ".join(f"事件 {n}" for n in numbers[:80])
        return head + "\n" + wide[:40000], meta

    if suffix in (".wer",):
        meta["input_kind"] = "wer"
        return decode_bytes(data)[:MAX_INPUT_CHARS], meta

    meta["input_kind"] = "text"
    return decode_bytes(data)[:MAX_INPUT_CHARS], meta


__all__ = [
    "Signal",
    "Extraction",
    "extract",
    "extract_text_from_file",
    "parse_crash_dump",
    "extract_wide_strings",
    "decode_bytes",
    "ZH_PHRASES",
]
