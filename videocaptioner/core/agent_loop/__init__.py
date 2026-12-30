"""Agent Loop 基础设施模块

提供统一的 Agent Loop 抽象基类，消除翻译/优化/断句三处重复代码。
"""

from .base import BaseAgentLoop

__all__ = ["BaseAgentLoop"]
