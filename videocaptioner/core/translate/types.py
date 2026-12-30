"""翻译器类型枚举"""

from enum import Enum
from typing import Optional


class TranslatorType(Enum):
    """翻译器类型"""

    OPENAI = "openai"
    GOOGLE = "google"
    BING = "bing"
    DEEPLX = "deeplx"
    BAIDU = "baidu"
    TENCENT = "tencent"


class TargetLanguage(Enum):
    """目标语言枚举"""

    # 中文
    SIMPLIFIED_CHINESE = "简体中文"
    TRADITIONAL_CHINESE = "繁体中文"

    # 英语
    ENGLISH = "英语"
    ENGLISH_US = "英语(美国)"
    ENGLISH_UK = "英语(英国)"

    # 亚洲语言
    JAPANESE = "日本語"
    KOREAN = "韩语"
    CANTONESE = "粤语"
    THAI = "泰语"
    VIETNAMESE = "越南语"
    INDONESIAN = "印尼语"
    MALAY = "马来语"
    TAGALOG = "菲律宾语"

    # 欧洲语言
    FRENCH = "法语"
    GERMAN = "德语"
    SPANISH = "西班牙语"
    SPANISH_LATAM = "西班牙语(拉丁美洲)"
    RUSSIAN = "俄语"
    PORTUGUESE = "葡萄牙语"
    PORTUGUESE_BR = "葡萄牙语(巴西)"
    PORTUGUESE_PT = "葡萄牙语(葡萄牙)"
    ITALIAN = "意大利语"
    DUTCH = "荷兰语"
    POLISH = "波兰语"
    TURKISH = "土耳其语"
    GREEK = "希腊语"
    CZECH = "捷克语"
    SWEDISH = "瑞典语"
    DANISH = "丹麦语"
    FINNISH = "芬兰语"
    NORWEGIAN = "挪威语"
    HUNGARIAN = "匈牙利语"
    ROMANIAN = "罗马尼亚语"
    BULGARIAN = "保加利亚语"
    UKRAINIAN = "乌克兰语"

    # 中东语言
    ARABIC = "阿拉伯语"
    HEBREW = "希伯来语"
    PERSIAN = "波斯语"


# Google Translate 语言代码映射
GOOGLE_LANG_MAP = {
    # 中文
    TargetLanguage.SIMPLIFIED_CHINESE: "zh-CN",
    TargetLanguage.TRADITIONAL_CHINESE: "zh-TW",
    # 英语
    TargetLanguage.ENGLISH: "en",
    TargetLanguage.ENGLISH_US: "en",
    TargetLanguage.ENGLISH_UK: "en",
    # 亚洲语言
    TargetLanguage.JAPANESE: "ja",
    TargetLanguage.KOREAN: "ko",
    TargetLanguage.CANTONESE: "yue",
    TargetLanguage.THAI: "th",
    TargetLanguage.VIETNAMESE: "vi",
    TargetLanguage.INDONESIAN: "id",
    TargetLanguage.MALAY: "ms",
    TargetLanguage.TAGALOG: "tl",
    # 欧洲语言
    TargetLanguage.FRENCH: "fr",
    TargetLanguage.GERMAN: "de",
    TargetLanguage.SPANISH: "es",
    TargetLanguage.SPANISH_LATAM: "es",
    TargetLanguage.RUSSIAN: "ru",
    TargetLanguage.PORTUGUESE: "pt",
    TargetLanguage.PORTUGUESE_BR: "pt",
    TargetLanguage.PORTUGUESE_PT: "pt",
    TargetLanguage.ITALIAN: "it",
    TargetLanguage.DUTCH: "nl",
    TargetLanguage.POLISH: "pl",
    TargetLanguage.TURKISH: "tr",
    TargetLanguage.GREEK: "el",
    TargetLanguage.CZECH: "cs",
    TargetLanguage.SWEDISH: "sv",
    TargetLanguage.DANISH: "da",
    TargetLanguage.FINNISH: "fi",
    TargetLanguage.NORWEGIAN: "no",
    TargetLanguage.HUNGARIAN: "hu",
    TargetLanguage.ROMANIAN: "ro",
    TargetLanguage.BULGARIAN: "bg",
    TargetLanguage.UKRAINIAN: "uk",
    # 中东语言
    TargetLanguage.ARABIC: "ar",
    TargetLanguage.HEBREW: "he",
    TargetLanguage.PERSIAN: "fa",
}

# Bing Translator 语言代码映射
BING_LANG_MAP = {
    # 中文
    TargetLanguage.SIMPLIFIED_CHINESE: "zh-Hans",
    TargetLanguage.TRADITIONAL_CHINESE: "zh-Hant",
    # 英语
    TargetLanguage.ENGLISH: "en",
    TargetLanguage.ENGLISH_US: "en",
    TargetLanguage.ENGLISH_UK: "en",
    # 亚洲语言
    TargetLanguage.JAPANESE: "ja",
    TargetLanguage.KOREAN: "ko",
    TargetLanguage.CANTONESE: "yue",
    TargetLanguage.THAI: "th",
    TargetLanguage.VIETNAMESE: "vi",
    TargetLanguage.INDONESIAN: "id",
    TargetLanguage.MALAY: "ms",
    TargetLanguage.TAGALOG: "fil",
    # 欧洲语言
    TargetLanguage.FRENCH: "fr",
    TargetLanguage.GERMAN: "de",
    TargetLanguage.SPANISH: "es",
    TargetLanguage.SPANISH_LATAM: "es",
    TargetLanguage.RUSSIAN: "ru",
    TargetLanguage.PORTUGUESE: "pt",
    TargetLanguage.PORTUGUESE_BR: "pt",
    TargetLanguage.PORTUGUESE_PT: "pt-PT",
    TargetLanguage.ITALIAN: "it",
    TargetLanguage.DUTCH: "nl",
    TargetLanguage.POLISH: "pl",
    TargetLanguage.TURKISH: "tr",
    TargetLanguage.GREEK: "el",
    TargetLanguage.CZECH: "cs",
    TargetLanguage.SWEDISH: "sv",
    TargetLanguage.DANISH: "da",
    TargetLanguage.FINNISH: "fi",
    TargetLanguage.NORWEGIAN: "nb",
    TargetLanguage.HUNGARIAN: "hu",
    TargetLanguage.ROMANIAN: "ro",
    TargetLanguage.BULGARIAN: "bg",
    TargetLanguage.UKRAINIAN: "uk",
    # 中东语言
    TargetLanguage.ARABIC: "ar",
    TargetLanguage.HEBREW: "he",
    TargetLanguage.PERSIAN: "fa",
}

# 百度翻译开放平台语言代码映射(通用翻译 API)
# 注意百度代码与 ISO 不同: 日语 jp / 法语 fra / 西班牙 spa / 阿拉伯 ara /
# 保加利亚 bul / 丹麦 dan / 芬兰 fin / 罗马尼亚 rom / 瑞典 swe / 越南 vie
# 不支持: MALAY、TAGALOG、NORWEGIAN、TURKISH、UKRAINIAN、HEBREW、PERSIAN
BAIDU_LANG_MAP = {
    # 中文
    TargetLanguage.SIMPLIFIED_CHINESE: "zh",
    TargetLanguage.TRADITIONAL_CHINESE: "cht",
    # 英语
    TargetLanguage.ENGLISH: "en",
    TargetLanguage.ENGLISH_US: "en",
    TargetLanguage.ENGLISH_UK: "en",
    # 亚洲语言
    TargetLanguage.JAPANESE: "jp",
    TargetLanguage.KOREAN: "kor",
    TargetLanguage.CANTONESE: "yue",
    TargetLanguage.THAI: "th",
    TargetLanguage.VIETNAMESE: "vie",
    # 欧洲语言
    TargetLanguage.FRENCH: "fra",
    TargetLanguage.GERMAN: "de",
    TargetLanguage.SPANISH: "spa",
    TargetLanguage.SPANISH_LATAM: "spa",
    TargetLanguage.RUSSIAN: "ru",
    TargetLanguage.PORTUGUESE: "pt",
    TargetLanguage.PORTUGUESE_BR: "pt",
    TargetLanguage.PORTUGUESE_PT: "pt",
    TargetLanguage.ITALIAN: "it",
    TargetLanguage.DUTCH: "nl",
    TargetLanguage.POLISH: "pl",
    TargetLanguage.GREEK: "el",
    TargetLanguage.CZECH: "cs",
    TargetLanguage.SWEDISH: "swe",
    TargetLanguage.DANISH: "dan",
    TargetLanguage.FINNISH: "fin",
    TargetLanguage.HUNGARIAN: "hu",
    TargetLanguage.ROMANIAN: "rom",
    TargetLanguage.BULGARIAN: "bul",
    # 中东语言
    TargetLanguage.ARABIC: "ara",
}

# 腾讯云机器翻译语言代码映射(TMT, 支持语种最全)
# 不支持: TAGALOG(菲律宾语)
TENCENT_LANG_MAP = {
    # 中文
    TargetLanguage.SIMPLIFIED_CHINESE: "zh",
    TargetLanguage.TRADITIONAL_CHINESE: "zh-TW",
    # 英语
    TargetLanguage.ENGLISH: "en",
    TargetLanguage.ENGLISH_US: "en",
    TargetLanguage.ENGLISH_UK: "en",
    # 亚洲语言
    TargetLanguage.JAPANESE: "ja",
    TargetLanguage.KOREAN: "ko",
    TargetLanguage.CANTONESE: "yue",
    TargetLanguage.THAI: "th",
    TargetLanguage.VIETNAMESE: "vi",
    TargetLanguage.INDONESIAN: "id",
    TargetLanguage.MALAY: "ms",
    # 欧洲语言
    TargetLanguage.FRENCH: "fr",
    TargetLanguage.GERMAN: "de",
    TargetLanguage.SPANISH: "es",
    TargetLanguage.SPANISH_LATAM: "es",
    TargetLanguage.RUSSIAN: "ru",
    TargetLanguage.PORTUGUESE: "pt",
    TargetLanguage.PORTUGUESE_BR: "pt",
    TargetLanguage.PORTUGUESE_PT: "pt",
    TargetLanguage.ITALIAN: "it",
    TargetLanguage.DUTCH: "nl",
    TargetLanguage.POLISH: "pl",
    TargetLanguage.TURKISH: "tr",
    TargetLanguage.GREEK: "el",
    TargetLanguage.CZECH: "cs",
    TargetLanguage.SWEDISH: "sv",
    TargetLanguage.DANISH: "da",
    TargetLanguage.FINNISH: "fi",
    TargetLanguage.NORWEGIAN: "no",
    TargetLanguage.HUNGARIAN: "hu",
    TargetLanguage.ROMANIAN: "ro",
    TargetLanguage.BULGARIAN: "bg",
    TargetLanguage.UKRAINIAN: "uk",
    # 中东语言
    TargetLanguage.ARABIC: "ar",
    TargetLanguage.HEBREW: "he",
    TargetLanguage.PERSIAN: "fa",
}

# DeepL 语言代码映射
DEEPL_LANG_MAP = {
    # 中文
    TargetLanguage.SIMPLIFIED_CHINESE: "zh-Hans",
    TargetLanguage.TRADITIONAL_CHINESE: "zh-Hant",
    # 英语
    TargetLanguage.ENGLISH: "en",
    TargetLanguage.ENGLISH_US: "en-US",
    TargetLanguage.ENGLISH_UK: "en-GB",
    # 亚洲语言
    TargetLanguage.JAPANESE: "ja",
    TargetLanguage.KOREAN: "ko",
    TargetLanguage.INDONESIAN: "id",
    # 欧洲语言
    TargetLanguage.FRENCH: "fr",
    TargetLanguage.GERMAN: "de",
    TargetLanguage.SPANISH: "es",
    TargetLanguage.RUSSIAN: "ru",
    TargetLanguage.PORTUGUESE: "pt",
    TargetLanguage.PORTUGUESE_BR: "pt-BR",
    TargetLanguage.PORTUGUESE_PT: "pt-PT",
    TargetLanguage.ITALIAN: "it",
    TargetLanguage.DUTCH: "nl",
    TargetLanguage.POLISH: "pl",
    TargetLanguage.TURKISH: "tr",
    TargetLanguage.GREEK: "el",
    TargetLanguage.CZECH: "cs",
    TargetLanguage.SWEDISH: "sv",
    TargetLanguage.DANISH: "da",
    TargetLanguage.FINNISH: "fi",
    TargetLanguage.NORWEGIAN: "nb",
    TargetLanguage.HUNGARIAN: "hu",
    TargetLanguage.ROMANIAN: "ro",
    TargetLanguage.BULGARIAN: "bg",
    TargetLanguage.UKRAINIAN: "uk",
    # 中东语言
    TargetLanguage.ARABIC: "ar",
}


# NVIDIA Riva 专用翻译模型(nvidia/riva-translate-*)语言对标签映射。
# 该模型是纯 NMT 模型, 仅在 system message 为 "源-目标" 语言对标签
# (如 en-zh-cn)的官方格式下正常工作; 通用 instruct 提示词会让它输出
# 随机语种(实测挪威语/丹麦语)。模型仅支持英语与其他语言互译, 故
# 源语言固定为英语(en); 目标语言不在支持列表时映射不到(返回 None)。
RIVA_LANG_PAIR_MAP = {
    # 中文
    TargetLanguage.SIMPLIFIED_CHINESE: "en-zh-cn",
    TargetLanguage.TRADITIONAL_CHINESE: "en-zh-tw",
    # 亚洲语言
    TargetLanguage.JAPANESE: "en-ja",
    TargetLanguage.KOREAN: "en-ko",
    TargetLanguage.THAI: "en-th",
    TargetLanguage.VIETNAMESE: "en-vi",
    TargetLanguage.INDONESIAN: "en-id",
    # 欧洲语言
    TargetLanguage.FRENCH: "en-fr",
    TargetLanguage.GERMAN: "en-de",
    TargetLanguage.SPANISH: "en-es-es",
    TargetLanguage.SPANISH_LATAM: "en-es-us",
    TargetLanguage.RUSSIAN: "en-ru",
    TargetLanguage.PORTUGUESE: "en-pt-pt",
    TargetLanguage.PORTUGUESE_BR: "en-pt-br",
    TargetLanguage.PORTUGUESE_PT: "en-pt-pt",
    TargetLanguage.ITALIAN: "en-it",
    TargetLanguage.DUTCH: "en-nl",
    TargetLanguage.POLISH: "en-pl",
    TargetLanguage.TURKISH: "en-tr",
    TargetLanguage.GREEK: "en-el",
    TargetLanguage.CZECH: "en-cs",
    TargetLanguage.SWEDISH: "en-sv",
    TargetLanguage.DANISH: "en-da",
    TargetLanguage.FINNISH: "en-fi",
    TargetLanguage.NORWEGIAN: "en-no",
    TargetLanguage.HUNGARIAN: "en-hu",
    TargetLanguage.ROMANIAN: "en-ro",
    TargetLanguage.BULGARIAN: "en-bg",
    TargetLanguage.UKRAINIAN: "en-uk",
    # 中东语言
    TargetLanguage.ARABIC: "en-ar",
    # 不支持: ENGLISH*(英→英无翻译意义)、CANTONESE、MALAY、TAGALOG、
    # HEBREW、PERSIAN(模型语言列表之外), 映射不到返回 None。
}


def get_riva_lang_pair(target_language: TargetLanguage) -> Optional[str]:
    """获取 Riva 专用翻译模型的语言对标签, 不支持时返回 None"""
    return RIVA_LANG_PAIR_MAP.get(target_language)


def get_language_code(target_language: TargetLanguage, translator_type: str) -> str:
    """
    获取翻译服务对应的语言代码

    Args:
        target_language: 目标语言枚举
        translator_type: 翻译器类型（google/bing/baidu/tencent/deeplx）

    Returns:
        语言代码字符串
    """
    lang_map = {
        "google": GOOGLE_LANG_MAP,
        "bing": BING_LANG_MAP,
        "baidu": BAIDU_LANG_MAP,
        "tencent": TENCENT_LANG_MAP,
        "deeplx": DEEPL_LANG_MAP,
    }

    # 获取对应的语言映射
    mapping = lang_map.get(translator_type, {})

    # 使用枚举的 value（中文名称）查找语言代码
    if target_language in mapping:
        return mapping[target_language]

    # 缺项显式报错，不静默回退简体中文 —— 与百度/腾讯翻译器的处理一致，
    # 静默回退会让用户选越南语等组合时整部字幕被翻成中文且毫无提示
    # （google/bing 映射已全覆盖枚举，实际只有 deeplx 可能走到这里）
    raise RuntimeError(
        f"{translator_type} 翻译不支持目标语言: {target_language.value}，"
        f"请更换目标语言或改用其他翻译服务"
    )


def is_riva_model(model: str) -> bool:
    """判断是否为 Riva 专用翻译模型。

    Riva 系列模型 (nvidia/riva-translate-*) 采用特殊的 system prompt 格式
    (语言对标签如 "en-zh-cn")，不兼容通用指令格式。

    Args:
        model: 模型名称字符串

    Returns:
        True 如果是 Riva 专用模型
    """
    if not model:
        return False
    model_lower = model.lower()
    return "riva" in model_lower and "translate" in model_lower
