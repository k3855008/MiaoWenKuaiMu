"""GPU 架构检测测试：验证各代系显卡到 compute_type 的映射

通过 monkeypatch `_get_all_gpu_names` 模拟不同 GPU，避免依赖真实硬件。
"""

import pytest

from videocaptioner.core.asr import faster_whisper as fw


@pytest.fixture(autouse=True)
def _clear_gpu_caches():
    """每个测试前后清空 lru_cache，确保 mock 生效"""
    for fn in (
        fw.detect_gpu_architecture,
        fw.is_rtx_50_series,
        fw.is_pascal_gpu,
    ):
        fn.cache_clear()
    yield
    for fn in (
        fw.detect_gpu_architecture,
        fw.is_rtx_50_series,
        fw.is_pascal_gpu,
    ):
        fn.cache_clear()


def _patch_gpus(monkeypatch, names):
    monkeypatch.setattr(fw, "_get_all_gpu_names", lambda: names)


class TestDetectGpuArchitecture:
    @pytest.mark.parametrize(
        "gpu_name,expected_arch,expected_compute",
        [
            # RTX 50 系 (Blackwell)
            ("NVIDIA GeForce RTX 5090", "rtx50", "float16"),
            ("NVIDIA GeForce RTX 5080", "rtx50", "float16"),
            ("NVIDIA GeForce RTX 5070 Ti", "rtx50", "float16"),
            # Ada (RTX 40 系)
            ("NVIDIA GeForce RTX 4090", "ada", "bfloat16"),
            ("NVIDIA GeForce RTX 4080 SUPER", "ada", "bfloat16"),
            ("NVIDIA GeForce RTX 4060 Laptop GPU", "ada", "bfloat16"),
            # Ampere (RTX 30 系)
            ("NVIDIA GeForce RTX 3090", "ampere", "float16"),
            ("NVIDIA GeForce RTX 3080", "ampere", "float16"),
            ("NVIDIA GeForce RTX 3060", "ampere", "float16"),
            ("NVIDIA A100-SXM4-40GB", "ampere", "float16"),
            # Turing (RTX 20 / GTX 16)
            ("NVIDIA GeForce RTX 2080 Ti", "turing", "float16"),
            ("NVIDIA GeForce RTX 2060", "turing", "float16"),
            ("NVIDIA GeForce GTX 1660 SUPER", "turing", "float16"),
            ("Tesla T4", "turing", "float16"),
            # Pascal (GTX 10 系)
            ("NVIDIA GeForce GTX 1080 Ti", "pascal", "int8"),
            ("NVIDIA GeForce GTX 1080", "pascal", "int8"),
            ("NVIDIA GeForce GTX 1060 6GB", "pascal", "int8"),
            ("NVIDIA GeForce MX150", "pascal", "int8"),
            ("Tesla P40", "pascal", "int8"),
        ],
    )
    def test_arch_mapping(self, monkeypatch, gpu_name, expected_arch, expected_compute):
        _patch_gpus(monkeypatch, [gpu_name])
        arch, compute = fw.detect_gpu_architecture()
        assert arch == expected_arch, f"{gpu_name} 架构误判: {arch}"
        assert compute == expected_compute, f"{gpu_name} compute_type 误判: {compute}"

    def test_no_gpu_returns_unknown(self, monkeypatch):
        """无 GPU 时应返回 unknown/auto（交由 faster-whisper 默认）"""
        _patch_gpus(monkeypatch, [])
        arch, compute = fw.detect_gpu_architecture()
        assert arch == "unknown"
        assert compute == "auto"

    def test_multiple_gpus_priority(self, monkeypatch):
        """多卡时取最高架构（RTX 50 优先于 Pascal）"""
        _patch_gpus(monkeypatch, ["NVIDIA GeForce GTX 1080", "NVIDIA GeForce RTX 5090"])
        arch, compute = fw.detect_gpu_architecture()
        assert arch == "rtx50"

    def test_gtx16_not_pascal(self, monkeypatch):
        """GTX 16 系属于 Turing, 不应被判为 Pascal（常见误判点）"""
        _patch_gpus(monkeypatch, ["NVIDIA GeForce GTX 1650"])
        assert fw.is_pascal_gpu() is False
        arch, _ = fw.detect_gpu_architecture()
        assert arch == "turing"


class TestLegacyDetectors:
    def test_is_rtx_50_series_true(self, monkeypatch):
        _patch_gpus(monkeypatch, ["NVIDIA GeForce RTX 5090"])
        assert fw.is_rtx_50_series() is True

    def test_is_rtx_50_series_false(self, monkeypatch):
        _patch_gpus(monkeypatch, ["NVIDIA GeForce RTX 4090"])
        assert fw.is_rtx_50_series() is False

    def test_is_pascal_gpu_true(self, monkeypatch):
        _patch_gpus(monkeypatch, ["NVIDIA GeForce GTX 1080"])
        assert fw.is_pascal_gpu() is True

    def test_is_pascal_gpu_false_on_rtx(self, monkeypatch):
        _patch_gpus(monkeypatch, ["NVIDIA GeForce RTX 3080"])
        assert fw.is_pascal_gpu() is False