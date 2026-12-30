#!/usr/bin/env python3
"""配置项文档自动生成脚本

从 config.py 解析所有 ConfigItem，生成 Markdown 格式的配置参考文档。
使用 AST 解析，比正则更可靠。
"""

import ast
from pathlib import Path


CONFIG_FILE = Path(__file__).parent.parent / "videocaptioner" / "ui" / "common" / "config.py"
OUTPUT_FILE = Path(__file__).parent.parent / "docs" / "config-reference.md"


CONFIG_ITEM_CLASSES = {
    "ConfigItem",
    "OptionsConfigItem", 
    "RangeConfigItem",
}


def parse_config_items():
    """使用 AST 解析 config.py 中的所有 ConfigItem 定义

    配置项定义在 Config(QConfig) 类内部，需要遍历类体。
    """
    content = CONFIG_FILE.read_text(encoding="utf-8")
    tree = ast.parse(content)

    items = []

    def _collect_assignments(nodes):
        """从节点列表中收集 ConfigItem 赋值"""
        for node in nodes:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        var_name = target.id

                        # 检查是否为 ConfigItem 类调用
                        if isinstance(node.value, ast.Call):
                            func = node.value.func
                            if isinstance(func, ast.Name) and func.id in CONFIG_ITEM_CLASSES:
                                # 提取参数
                                args = node.value.args
                                if len(args) >= 3:
                                    section = ast.literal_eval(args[0]) if isinstance(args[0], ast.Constant) else ""
                                    key = ast.literal_eval(args[1]) if isinstance(args[1], ast.Constant) else ""
                                    default = ast.unparse(args[2]) if hasattr(ast, 'unparse') else ast.dump(args[2])
                                else:
                                    section = key = default = ""

                                items.append({
                                    'name': var_name,
                                    'section': section,
                                    'key': key,
                                    'default': default,
                                    'class': func.id,
                                })

    for node in tree.body:
        # 模块顶层赋值（兼容直接定义的情况）
        if isinstance(node, ast.Assign):
            _collect_assignments([node])
        # 类内部赋值（Config 类）
        elif isinstance(node, ast.ClassDef):
            _collect_assignments(node.body)

    return items


def categorize_items(items):
    """按 section 分类"""
    categories = {}
    for item in items:
        section = item['section']
        if section not in categories:
            categories[section] = []
        categories[section].append(item)
    return categories


def generate_markdown(categories):
    """生成 Markdown 文档"""
    lines = [
        "# 配置项参考文档",
        "",
        "> 自动生成自 `videocaptioner/ui/common/config.py`",
        "",
        "| 配置键 | 类型 | 默认值 | 说明 | UI入口 | 生效模块 | 影响范围 |",
        "|--------|------|--------|------|--------|----------|----------|",
    ]
    
    section_order = [
        "LLM",
        "Translate",
        "Transcribe",
        "Whisper",
        "FasterWhisper",
        "WhisperAPI",
        "Subtitle",
        "Video",
        "SubtitleStyle",
        "RoundedBgStyle",
        "Batch",
        "Save",
        "MainWindow",
        "Update",
        "Cache",
    ]
    
    for section in section_order:
        if section not in categories:
            continue
            
        lines.append(f"| **{section}** | | | | | | |")
        
        for item in categories[section]:
            name = item['name']
            default = item['default']
            type_str = infer_type(item['class'])
            desc = infer_description(name)
            ui_entry = infer_ui_entry(name, section)
            module = infer_module(name)
            impact = infer_impact(name)
            
            lines.append(f"| `{name}` | {type_str} | `{default}` | {desc} | {ui_entry} | {module} | {impact} |")
    
    return "\n".join(lines)


def infer_type(class_name):
    """推断配置类型"""
    types = {
        "OptionsConfigItem": "enum",
        "RangeConfigItem": "range",
        "ConfigItem": "string",
    }
    return types.get(class_name, "string")


def infer_description(name):
    """根据名称推断说明"""
    descriptions = {
        # LLM
        "llm_service": "LLM 服务提供商",
        "llm_proxy_enabled": "是否启用代理",
        "llm_proxy_url": "手动代理地址",
        "openai_model": "OpenAI 模型名称",
        "openai_api_key": "OpenAI API Key",
        "openai_api_base": "OpenAI API Base URL",
        "silicon_cloud_model": "SiliconCloud 模型",
        "silicon_cloud_api_key": "SiliconCloud API Key",
        "silicon_cloud_api_base": "SiliconCloud API Base",
        "deepseek_model": "DeepSeek 模型",
        "deepseek_api_key": "DeepSeek API Key",
        "deepseek_api_base": "DeepSeek API Base",
        "ollama_model": "Ollama 模型",
        "ollama_api_key": "Ollama API Key",
        "ollama_api_base": "Ollama API Base",
        "lm_studio_model": "LM Studio 模型",
        "lm_studio_api_key": "LM Studio API Key",
        "lm_studio_api_base": "LM Studio API Base",
        "gemini_model": "Gemini 模型",
        "gemini_api_key": "Gemini API Key",
        "gemini_api_base": "Gemini API Base",
        "chatglm_model": "ChatGLM 模型",
        "chatglm_api_key": "ChatGLM API Key",
        "chatglm_api_base": "ChatGLM API Base",
        
        # Translate
        "translator_service": "翻译服务提供商",
        "need_reflect_translate": "是否启用反思翻译",
        "deeplx_endpoint": "DeepLx 后端地址",
        "batch_size": "批处理大小",
        "thread_num": "并发线程数",
        
        # Transcribe
        "transcribe_model": "转录模型",
        "transcribe_output_format": "输出格式",
        "transcribe_language": "转录语言",
        
        # Whisper
        "whisper_model": "Whisper.cpp 模型",
        
        # FasterWhisper
        "faster_whisper_program": "程序文件名",
        "faster_whisper_model": "模型版本",
        "faster_whisper_model_dir": "模型目录",
        "faster_whisper_bin_dir": "程序目录",
        "faster_whisper_device": "运行设备",
        "faster_whisper_vad_filter": "VAD 过滤开关",
        "faster_whisper_vad_threshold": "VAD 阈值",
        "faster_whisper_vad_method": "VAD 方法",
        "faster_whisper_ff_mdx_kim2": "人声分离开关",
        "faster_whisper_one_word": "逐词时间戳",
        "faster_whisper_prompt": "初始提示词",
        
        # WhisperAPI
        "whisper_api_base": "API Base URL",
        "whisper_api_key": "API Key",
        "whisper_api_model": "API 模型",
        "whisper_api_prompt": "API 提示词",
        
        # Subtitle
        "need_optimize": "是否优化字幕",
        "need_translate": "是否翻译字幕",
        "need_split": "是否语义断句",
        "target_language": "目标语言",
        "max_word_count_cjk": "中文最大字数",
        "max_word_count_english": "英文最大单词数",
        "custom_prompt_text": "自定义提示词",
        
        # Video
        "soft_subtitle": "软字幕开关",
        "need_video": "是否合成视频",
        "video_quality": "视频质量",
        "use_subtitle_style": "使用字幕样式",
        
        # SubtitleStyle
        "subtitle_style_name": "样式名称",
        "subtitle_layout": "字幕布局",
        "subtitle_preview_image": "预览图片",
        "subtitle_render_mode": "渲染模式",
        
        # RoundedBgStyle
        "rounded_bg_font_name": "字体名称",
        "rounded_bg_font_size": "字体大小",
        "rounded_bg_color": "背景颜色",
        "rounded_bg_text_color": "文字颜色",
        "rounded_bg_corner_radius": "圆角半径",
        "rounded_bg_padding_h": "水平内边距",
        "rounded_bg_padding_v": "垂直内边距",
        "rounded_bg_margin_bottom": "底部边距",
        "rounded_bg_line_spacing": "行间距",
        "rounded_bg_letter_spacing": "字间距",
        
        # Batch
        "batch_max_concurrent": "最大并发任务数",
        
        # Save
        "work_dir": "工作目录",
        "output_prefix": "输出文件前缀",
        
        # MainWindow
        "micaEnabled": "Mica 效果",
        "dpiScale": "DPI 缩放",
        "language": "界面语言",
        
        # Update
        "checkUpdateAtStartUp": "启动时检查更新",
        
        # Cache
        "cache_enabled": "缓存开关",
    }
    
    return descriptions.get(name, "配置项")


def infer_ui_entry(name, section):
    """推断 UI 入口"""
    return "设置界面"


def infer_module(name):
    """推断生效模块"""
    modules = {
        "llm_service": "LLMClient",
        "openai_model": "LLMTranslator/SubtitleOptimizer/Splitter",
        "translator_service": "TranslatorFactory",
        "transcribe_model": "TaskFactory/FasterWhisperASR",
        "faster_whisper_model": "FasterWhisperASR",
        "faster_whisper_device": "FasterWhisperASR",
        "faster_whisper_vad_filter": "FasterWhisperASR",
        "faster_whisper_vad_threshold": "FasterWhisperASR",
        "faster_whisper_vad_method": "FasterWhisperASR",
        "faster_whisper_ff_mdx_kim2": "FasterWhisperASR",
        "faster_whisper_prompt": "FasterWhisperASR",
        "need_optimize": "SubtitleOptimizer",
        "need_translate": "LLMTranslator",
        "need_split": "SubtitleSplitter",
        "custom_prompt_text": "LLMTranslator/SubtitleOptimizer",
        "video_quality": "VideoSynthesisThread",
        "cache_enabled": "CacheManager",
    }
    return modules.get(name, "多模块")


def infer_impact(name):
    """推断影响范围"""
    impacts = {
        "llm_service": "切换 LLM 提供商",
        "openai_model": "影响翻译/优化/断句质量与成本",
        "translator_service": "切换翻译引擎",
        "transcribe_model": "切换 ASR 引擎",
        "faster_whisper_model": "影响转录准确率/速度/显存",
        "faster_whisper_device": "GPU/CPU 切换，影响速度",
        "faster_whisper_vad_filter": "影响断句边界检测",
        "faster_whisper_vad_threshold": "影响语音检测灵敏度",
        "faster_whisper_prompt": "提高专有名词识别率",
        "need_optimize": "开启字幕纠错",
        "need_translate": "开启字幕翻译",
        "need_split": "生成词级时间戳",
        "custom_prompt_text": "固定术语/人名翻译",
        "video_quality": "影响输出视频体积/清晰度",
        "cache_enabled": "控制是否复用 ASR/LLM 结果",
    }
    return impacts.get(name, "参数调优")


def main():
    print("解析配置项...")
    items = parse_config_items()
    print(f"找到 {len(items)} 个配置项")
    
    categories = categorize_items(items)
    
    print("生成文档...")
    markdown = generate_markdown(categories)
    
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(markdown, encoding="utf-8")
    print(f"文档已生成: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()