"""集成烟雾测试：全模块导入 + 关键路径联通性

不依赖网络与 GPU，验证重构后各模块可正常组装。
"""

import pytest

from videocaptioner.core.constants import MAX_AGENT_STEPS


class TestModuleImports:
    def test_core_modules_import(self):
        from videocaptioner.core.agent_loop import BaseAgentLoop  # noqa: F401
        from videocaptioner.core.asr.faster_whisper import FasterWhisperASR  # noqa: F401
        from videocaptioner.core.optimize.optimize import SubtitleOptimizer  # noqa: F401
        from videocaptioner.core.split.split_by_llm import split_by_llm  # noqa: F401
        from videocaptioner.core.translate.llm_translator import LLMTranslator  # noqa: F401
        from videocaptioner.core.utils.json_utils import extract_json  # noqa: F401
        from videocaptioner.core.utils.worker_lifecycle import managed_workers  # noqa: F401

    def test_ui_modules_import(self):
        from videocaptioner.ui.task_factory import TaskFactory  # noqa: F401
        from videocaptioner.ui.thread.batch_process_thread import BatchProcessThread  # noqa: F401
        from videocaptioner.ui.thread.subtitle_thread import SubtitleThread  # noqa: F401


class TestGpuDetectionSmoke:
    def test_detect_architecture_returns_valid_pair(self):
        """真实环境下检测应返回合法的 (arch, compute_type) 组合"""
        from videocaptioner.core.asr.faster_whisper import detect_gpu_architecture

        arch, compute = detect_gpu_architecture()
        assert arch in ("rtx50", "ada", "ampere", "turing", "pascal", "unknown")
        assert compute in ("float16", "bfloat16", "int8", "auto")

    def test_no_duplicate_gpu_functions(self):
        """回归防护：faster_whisper 不应存在重复的 GPU 检测函数定义"""
        from pathlib import Path

        from videocaptioner.core.asr import faster_whisper

        src = Path(faster_whisper.__file__).read_text(encoding="utf-8")
        assert src.count("def is_rtx_50_series") == 1
        assert src.count("def is_pascal_gpu") == 1
        assert src.count("_PASCAL_GPU_RE = re.compile") == 1


class TestWorkerLifecycleSmoke:
    def test_managed_workers_calls_stop(self):
        from videocaptioner.core.utils.worker_lifecycle import managed_workers

        class _Worker:
            stopped = False

            def stop(self):
                self.stopped = True

        w = _Worker()
        with managed_workers(w):
            assert w.stopped is False
        assert w.stopped is True

    def test_managed_workers_skips_none_and_continues_on_error(self):
        from videocaptioner.core.utils.worker_lifecycle import managed_workers

        class _Bad:
            def stop(self):
                raise RuntimeError("boom")

        class _Good:
            stopped = False

            def stop(self):
                self.stopped = True

        good = _Good()
        with managed_workers(None, _Bad(), good):
            pass
        assert good.stopped is True  # 前一个 worker 出错不阻断后续清理


class TestCacheKeySmoke:
    def test_cache_key_has_fingerprint(self):
        from videocaptioner.core.entities import SubtitleProcessData
        from videocaptioner.core.translate.llm_translator import (
            LLMTranslator,
            _get_prompt_fingerprint,
        )
        from videocaptioner.core.translate.types import TargetLanguage

        t = LLMTranslator(
            thread_num=1, batch_num=10,
            target_language=TargetLanguage.SIMPLIFIED_CHINESE,
            model="gpt-4o-mini", custom_prompt="", is_reflect=False,
            update_callback=None,
        )
        key = t._get_cache_key([SubtitleProcessData(index=1, original_text="hello")])
        assert f":v{_get_prompt_fingerprint()}:" in key


class TestPromptSmoke:
    def test_all_core_prompts_render(self):
        """所有核心提示词在完整变量下应可渲染"""
        from videocaptioner.core.prompts import get_prompt

        assert get_prompt(
            "translate/standard", target_language="简体中文", custom_prompt=""
        )
        assert get_prompt(
            "translate/reflect", target_language="简体中文", custom_prompt=""
        )
        assert get_prompt(
            "translate/single", target_language="简体中文", custom_prompt="",
            source_text="hello",
        )
        assert get_prompt("optimize/subtitle")
        assert get_prompt(
            "split/sentence", max_word_count_cjk=18, max_word_count_english=12
        )

    def test_max_agent_steps_constant(self):
        assert MAX_AGENT_STEPS == 3