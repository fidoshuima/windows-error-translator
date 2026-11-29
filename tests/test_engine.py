"""引擎单元测试：python -m unittest discover -s tests -v

重点验证三件事：
1. 同一个错误在不同写法下都能命中同一条记录（归一化是否可靠）；
2. 分析结果结构完整，前端拿到不会崩；
3. 转储头部解析、报告生成这些边角逻辑不出错。
"""

from __future__ import annotations

import json
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import analyzer, extractors, knowledge  # noqa: E402


class TestTokenNormalization(unittest.TestCase):
    def test_hex_forms_collapse(self):
        """0x0000000A / 0xa / 0xA 必须落到同一个 token。"""
        for raw in ("0x0000000A", "0xa", "0xA", "0x0A"):
            self.assertIn("hex:10", knowledge.code_tokens(raw), raw)

    def test_hresult_is_not_confused_with_win32(self):
        """0x80070005 与 5 是两个不同 token，但都要能查。"""
        self.assertIn("hex:2147942405", knowledge.code_tokens("0x80070005"))
        self.assertIn("dec:5", knowledge.code_tokens("5"))

    def test_name_uppercased(self):
        self.assertIn("name:IRQL_NOT_LESS_OR_EQUAL", knowledge.code_tokens("irql_not_less_or_equal"))

    def test_event_wording(self):
        tokens = knowledge.code_tokens("事件 41")
        self.assertIn("dec:41", tokens)


class TestExtraction(unittest.TestCase):
    def test_stop_code_extracted(self):
        text = "STOP: 0x0000000A (0x0000000000000008, 0x0000000000000002)"
        result = extractors.extract(text)
        kinds = [s.kind for s in result.signals]
        self.assertIn("hex", kinds)
        self.assertTrue(any(s.value.lower() == "0x0000000a" for s in result.signals))

    def test_bugcheck_name_extracted(self):
        result = extractors.extract("CRITICAL_PROCESS_DIED")
        self.assertTrue(any("name" == s.kind for s in result.signals))

    def test_event_id_needs_context(self):
        """裸数字不该被当成事件 ID。"""
        result = extractors.extract("我今年 41 岁")
        self.assertFalse([s for s in result.signals if s.kind == "event"])

    def test_module_extracted(self):
        result = extractors.extract("Faulting module name: nvlddmkm.sys, version: 32.0.15")
        self.assertIn("nvlddmkm.sys", result.modules)

    def test_chinese_phrase_maps_to_keyword(self):
        result = extractors.extract("系统找不到指定的文件。")
        self.assertTrue(result.phrases)

    def test_empty_input_is_safe(self):
        result = extractors.extract("")
        self.assertEqual(result.signals, [])
        self.assertEqual(result.tokens, [])


class TestDumpHeader(unittest.TestCase):
    def _make_header(self, bugcheck: int) -> bytes:
        buf = bytearray(0x60)
        buf[0x00:0x04] = b"PAGE"
        buf[0x04:0x08] = b"DU64"
        struct.pack_into("<HH", buf, 0x08, 15, 19041)
        struct.pack_into("<I", buf, 0x38, bugcheck)
        struct.pack_into("<Q", buf, 0x40, 0x8)
        struct.pack_into("<Q", buf, 0x48, 0x2)
        return bytes(buf)

    def test_bugcheck_read_from_header(self):
        meta = extractors.parse_crash_dump(self._make_header(0x0000000A))
        self.assertEqual(meta["bugcheck"], "0x0000000A")
        self.assertEqual(meta["format"], "kernel-dump-64")
        self.assertEqual(meta["parameters"][0], "0x8")

    def test_short_file_returns_empty(self):
        meta = extractors.parse_crash_dump(b"PAGE")
        self.assertEqual(meta, {})


class TestAnalyzer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = analyzer.get_analyzer()

    def test_known_bsod_hits(self):
        result = self.engine.analyze("蓝屏了 STOP: 0x0000000A")
        self.assertEqual(result["kind"], "matched")
        self.assertTrue(result["verdict"]["title"])
        self.assertGreater(result["verdict"]["confidence"], 0.5)
        self.assertTrue(result["fixes"])

    def test_win32_hits(self):
        result = self.engine.analyze("错误 0x80070005 拒绝访问")
        self.assertEqual(result["kind"], "matched")
        joined = " ".join(result["codes"] or [])
        self.assertTrue("80070005" in joined, f"没记住命中码: {result['codes']}")

    def test_unknown_code_falls_back_gracefully(self):
        result = self.engine.analyze("报了个错 0xDEADBEEF 完全没见过")
        self.assertTrue(result["ok"])
        self.assertIn("verdict", result)
        self.assertTrue(result["fixes"], "兜底结果必须给出通用排查步骤")

    def test_report_markdown_contains_developer(self):
        result = self.engine.analyze("STOP: 0x0000000A")
        self.assertIn("fidoshuima", result["report_markdown"])

    def test_result_is_json_serializable(self):
        result = self.engine.analyze("事件 41 Kernel-Power")
        json.dumps(result, ensure_ascii=False)  # 不抛异常即通过

    def test_symptom_text_without_code(self):
        result = self.engine.analyze("电脑老是蓝屏，一天好几次，不知道怎么回事")
        self.assertTrue(result["ok"])
        self.assertIn(result["kind"], ("symptom", "playbook", "generic"))
        self.assertTrue(result["fixes"], "即使没命中条目也要给出可操作步骤")


class TestVerdictKinds(unittest.TestCase):
    """四种结论类型各自都要能产出完整、可渲染的结果。"""

    @classmethod
    def setUpClass(cls):
        cls.engine = analyzer.get_analyzer()

    def _assert_shape(self, result: dict) -> None:
        for key in ("verdict", "causes", "fixes", "signals", "diagnostics", "report_markdown"):
            self.assertIn(key, result)
        verdict = result["verdict"]
        for key in ("title", "plain", "severity", "severity_label", "confidence", "category"):
            self.assertIn(key, verdict)
        self.assertTrue(verdict["title"])
        self.assertTrue(verdict["plain"])
        json.dumps(result, ensure_ascii=False)

    def test_matched(self):
        result = self.engine.analyze("STOP: 0x0000000A")
        self.assertEqual(result["kind"], "matched")
        self._assert_shape(result)

    def test_driver_only_input(self):
        """只贴驱动名也要给结论，而不是"没收录"。

        允许三种形态：命中具体条目（如 nvlddmkm 的 13/14 事件）、
        凭驱动名给专项结论、或按症状推测——只要认出是哪个驱动并给出步骤即可。
        """
        result = self.engine.analyze("nvlddmkm.sys 蓝屏了")
        self.assertIn(result["kind"], ("driver", "matched", "symptom"))
        blob = json.dumps(result["verdict"], ensure_ascii=False).lower()
        self.assertIn("nvlddmkm", blob)
        self.assertTrue(result["fixes"])
        self._assert_shape(result)

    def test_playbook_fallback(self):
        result = self.engine.analyze("电脑老是蓝屏，一天好几次")
        self.assertEqual(result["kind"], "playbook")
        self._assert_shape(result)

    def test_generic_fallback(self):
        result = self.engine.analyze("今天天气不错但电脑有点热")
        self.assertEqual(result["kind"], "generic")
        self.assertTrue(result["fixes"], "兜底必须给通用排查手册")
        self._assert_shape(result)

    def test_bare_win32_code(self):
        """用户只粘一个 19，应该得到 Win32 错误而不是事件日志。"""
        result = self.engine.analyze("19")
        self.assertEqual(result["kind"], "matched")
        self.assertIn("WRITE_PROTECT", result["verdict"]["title"].upper())

    def test_bugcheck_wins_over_win32(self):
        """0x00000019 是蓝屏码，不能被 Win32 码 19 抢走。"""
        result = self.engine.analyze("0x00000019 BAD_POOL_HEADER")
        self.assertEqual(result["verdict"]["category"], "bsod")
        self.assertIn("BAD_POOL_HEADER", result["verdict"]["title"])

    def test_provider_event_id(self):
        """Display 4101 这种「提供者+数字」要能识别。"""
        result = self.engine.analyze("Display 4101 显示驱动已停止响应")
        self.assertEqual(result["kind"], "matched")
        self.assertIn("4101", result["verdict"]["title"])

    def test_missing_dll(self):
        result = self.engine.analyze("无法启动此程序，计算机中丢失 VCRUNTIME140.dll")
        self.assertEqual(result["kind"], "matched")
        self.assertIn("VCRUNTIME", json.dumps(result["verdict"], ensure_ascii=False).upper())


class TestAppAndGameErrors(unittest.TestCase):
    """软件与游戏报错：这类输入的关键词和系统报错完全不重叠，必须单独覆盖。"""

    @classmethod
    def setUpClass(cls):
        cls.engine = analyzer.get_analyzer()

    def test_ue_engine_marker(self):
        text = (
            "LowLevelFatalError [File:D:\\build\\Engine\\Source\\Runtime\\RenderCore.cpp] "
            "[Line: 1234] Unhandled Exception: EXCEPTION_ACCESS_VIOLATION reading address 0x00000000"
        )
        result = self.engine.analyze(text)
        kinds = {s["kind"] for s in result["signals"]}
        self.assertIn("marker", kinds, "引擎标记没抽出来")
        self.assertTrue(result["fixes"])
        # 手册必须是游戏相关，而不是蓝屏取证
        extra = result.get("extra_playbook") or {}
        joined = json.dumps(result, ensure_ascii=False)
        self.assertIn("游戏", joined + extra.get("title", ""))

    def test_unity_crash(self):
        result = self.engine.analyze("UnityPlayer.dll caused an Access Violation (0xc0000005)")
        self.assertIn("marker", {s["kind"] for s in result["signals"]})
        self.assertTrue(result["fixes"])

    def test_dxgi_error(self):
        result = self.engine.analyze("闪退日志：DXGI_ERROR_DEVICE_REMOVED 0x887A0005")
        self.assertEqual(result["kind"], "matched")
        self.assertIn("gfx", {s["kind"] for s in result["signals"]})

    def test_dotnet_exception(self):
        result = self.engine.analyze(
            "System.DllNotFoundException: 无法加载 DLL“x.dll”: 找不到指定的模块。"
        )
        self.assertIn("dotnet", {s["kind"] for s in result["signals"]})
        self.assertTrue(result["fixes"])

    def test_wer_faulting_module(self):
        text = (
            "Faulting application name: Game.exe, version: 1.0.0.0\n"
            "Faulting module name: nvlddmkm.sys, version: 32.0"
        )
        result = self.engine.analyze(text)
        meta = result["extraction"]["meta"]
        self.assertEqual(meta.get("faulting_app"), "Game.exe")
        self.assertEqual(meta.get("faulting_module"), "nvlddmkm.sys")
        self.assertIn("nvlddmkm.sys", result["extraction"]["modules"])

    def test_anticheat_playbook(self):
        result = self.engine.analyze("游戏提示 EasyAntiCheat 启动失败，进不去")
        blob = json.dumps(result, ensure_ascii=False)
        self.assertIn("反作弊", blob)

    def test_black_screen_playbook(self):
        result = self.engine.analyze("进游戏黑屏但有声音，切出来又好了")
        blob = json.dumps(result, ensure_ascii=False)
        self.assertIn("黑屏", blob)

    def test_game_errors_still_json_serializable(self):
        for text in (
            "LowLevelFatalError",
            "DXGI_ERROR_DEVICE_HUNG",
            "System.OutOfMemoryException",
            "Faulting module name: xxx.dll",
            "游戏闪退",
        ):
            json.dumps(self.engine.analyze(text), ensure_ascii=False)


class TestKnowledgeBase(unittest.TestCase):
    def test_kb_loaded(self):
        kb = knowledge.get_kb()
        self.assertGreater(len(kb.entries), 50)
        self.assertEqual(kb.errors, [], f"知识库加载报错: {kb.errors}")

    def test_every_entry_has_plain_text(self):
        kb = knowledge.get_kb()
        missing = [e["id"] for e in kb.entries if not e["plain"]]
        self.assertEqual(missing, [], f"这些条目缺人话解释: {missing[:10]}")

    def test_no_duplicate_ids(self):
        kb = knowledge.get_kb()
        ids = [e["id"] for e in kb.entries]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
