"""Agent Loop 与 LLM 调用的统一常量配置

集中管理各模块共享的超参数，避免硬编码分散导致维护困难。
"""

# ========== Agent Loop 最大重试次数 ==========
# 翻译、优化、断句均使用 3 轮验证修正
MAX_AGENT_STEPS: int = 3

# ========== LLM Temperature 预设 ==========
# 标准翻译：低温度保证准确性、减少幻译
TEMPERATURE_TRANSLATE_STANDARD: float = 0.3
# 反思翻译：稍高温度允许自我批判时的多样性
TEMPERATURE_TRANSLATE_REFLECT: float = 0.7
# 单条降级翻译：与标准模式一致
TEMPERATURE_TRANSLATE_SINGLE: float = 0.3
# Riva 专用模型：官方推荐低温度
TEMPERATURE_RIVA: float = 0.2
# 字幕优化：低温度保证改动最小化
TEMPERATURE_OPTIMIZE: float = 0.2
# 语义断句：极低温度保证确定性
TEMPERATURE_SPLIT: float = 0.1

# ========== 字幕优化验证阈值 ==========
# 相似度阈值：短文本(≤10词)放宽到 30%，长文本要求 70%
SIMILARITY_THRESHOLD_SHORT: float = 0.3
SIMILARITY_THRESHOLD_LONG: float = 0.7
SHORT_TEXT_WORD_LIMIT: int = 10

# ========== 译文语言校验 ==========
# 中文目标语言：要求 CJK 字符占比 ≥ 50%
CJK_RATIO_THRESHOLD: float = 0.5

# ========== 批处理默认配置 ==========
DEFAULT_BATCH_SIZE: int = 10
DEFAULT_THREAD_NUM: int = 10
MAX_BATCH_SIZE: int = 50
MAX_THREAD_NUM: int = 50

# ========== 进度阶段权重 ==========
# 转录+字幕：转录 50%、字幕 50%
PROGRESS_WEIGHT_TRANSCRIBE_HALF: float = 0.5
PROGRESS_WEIGHT_SUBTITLE_HALF: float = 0.5

# 全流程三阶段：各 33%
PROGRESS_WEIGHT_TRANSCRIBE_THIRD: float = 1 / 3
PROGRESS_WEIGHT_SUBTITLE_THIRD: float = 1 / 3
PROGRESS_WEIGHT_SYNTHESIS_THIRD: float = 1 / 3
