# 配置项参考文档

> 自动生成自 `videocaptioner/ui/common/config.py`

| 配置键 | 类型 | 默认值 | 说明 | UI入口 | 生效模块 | 影响范围 |
|--------|------|--------|------|--------|----------|----------|
| **LLM** | | | | | | |
| `llm_service` | enum | `LLMServiceEnum.OPENAI` | LLM 服务提供商 | 设置界面 | LLMClient | 切换 LLM 提供商 |
| `llm_proxy_enabled` | string | `False` | 是否启用代理 | 设置界面 | 多模块 | 参数调优 |
| `llm_proxy_url` | string | `''` | 手动代理地址 | 设置界面 | 多模块 | 参数调优 |
| `openai_model` | string | `'gpt-4o-mini'` | OpenAI 模型名称 | 设置界面 | LLMTranslator/SubtitleOptimizer/Splitter | 影响翻译/优化/断句质量与成本 |
| `openai_api_key` | string | `''` | OpenAI API Key | 设置界面 | 多模块 | 参数调优 |
| `openai_api_base` | string | `'https://api.openai.com/v1'` | OpenAI API Base URL | 设置界面 | 多模块 | 参数调优 |
| `silicon_cloud_model` | string | `'gpt-4o-mini'` | SiliconCloud 模型 | 设置界面 | 多模块 | 参数调优 |
| `silicon_cloud_api_key` | string | `''` | SiliconCloud API Key | 设置界面 | 多模块 | 参数调优 |
| `silicon_cloud_api_base` | string | `'https://api.siliconflow.cn/v1'` | SiliconCloud API Base | 设置界面 | 多模块 | 参数调优 |
| `deepseek_model` | string | `'deepseek-chat'` | DeepSeek 模型 | 设置界面 | 多模块 | 参数调优 |
| `deepseek_api_key` | string | `''` | DeepSeek API Key | 设置界面 | 多模块 | 参数调优 |
| `deepseek_api_base` | string | `'https://api.deepseek.com/v1'` | DeepSeek API Base | 设置界面 | 多模块 | 参数调优 |
| `ollama_model` | string | `'qwen3:8b'` | Ollama 模型 | 设置界面 | 多模块 | 参数调优 |
| `ollama_api_key` | string | `'ollama'` | Ollama API Key | 设置界面 | 多模块 | 参数调优 |
| `ollama_api_base` | string | `'http://localhost:11434/v1'` | Ollama API Base | 设置界面 | 多模块 | 参数调优 |
| `lm_studio_model` | string | `'qwen2.5:7b'` | LM Studio 模型 | 设置界面 | 多模块 | 参数调优 |
| `lm_studio_api_key` | string | `'lmstudio'` | LM Studio API Key | 设置界面 | 多模块 | 参数调优 |
| `lm_studio_api_base` | string | `'http://localhost:1234/v1'` | LM Studio API Base | 设置界面 | 多模块 | 参数调优 |
| `gemini_model` | string | `'gemini-pro'` | Gemini 模型 | 设置界面 | 多模块 | 参数调优 |
| `gemini_api_key` | string | `''` | Gemini API Key | 设置界面 | 多模块 | 参数调优 |
| `gemini_api_base` | string | `'https://generativelanguage.googleapis.com/v1beta/openai/'` | Gemini API Base | 设置界面 | 多模块 | 参数调优 |
| `chatglm_model` | string | `'glm-4'` | ChatGLM 模型 | 设置界面 | 多模块 | 参数调优 |
| `chatglm_api_key` | string | `''` | ChatGLM API Key | 设置界面 | 多模块 | 参数调优 |
| `chatglm_api_base` | string | `'https://open.bigmodel.cn/api/paas/v4'` | ChatGLM API Base | 设置界面 | 多模块 | 参数调优 |
| **Translate** | | | | | | |
| `translator_service` | enum | `TranslatorServiceEnum.BING` | 翻译服务提供商 | 设置界面 | TranslatorFactory | 切换翻译引擎 |
| `need_reflect_translate` | string | `False` | 是否启用反思翻译 | 设置界面 | 多模块 | 参数调优 |
| `deeplx_endpoint` | string | `''` | DeepLx 后端地址 | 设置界面 | 多模块 | 参数调优 |
| `batch_size` | range | `10` | 批处理大小 | 设置界面 | 多模块 | 参数调优 |
| `thread_num` | range | `10` | 并发线程数 | 设置界面 | 多模块 | 参数调优 |
| **Transcribe** | | | | | | |
| `transcribe_model` | enum | `TranscribeModelEnum.BIJIAN` | 转录模型 | 设置界面 | TaskFactory/FasterWhisperASR | 切换 ASR 引擎 |
| `transcribe_output_format` | enum | `TranscribeOutputFormatEnum.SRT` | 输出格式 | 设置界面 | 多模块 | 参数调优 |
| `transcribe_language` | enum | `TranscribeLanguageEnum.AUTO` | 转录语言 | 设置界面 | 多模块 | 参数调优 |
| **Whisper** | | | | | | |
| `whisper_model` | enum | `WhisperModelEnum.TINY` | Whisper.cpp 模型 | 设置界面 | 多模块 | 参数调优 |
| **FasterWhisper** | | | | | | |
| `faster_whisper_program` | string | `'faster-whisper-xxl.exe'` | 程序文件名 | 设置界面 | 多模块 | 参数调优 |
| `faster_whisper_model` | enum | `FasterWhisperModelEnum.TINY` | 模型版本 | 设置界面 | FasterWhisperASR | 影响转录准确率/速度/显存 |
| `faster_whisper_model_dir` | string | `str(MODEL_PATH)` | 模型目录 | 设置界面 | 多模块 | 参数调优 |
| `faster_whisper_bin_dir` | string | `''` | 程序目录 | 设置界面 | 多模块 | 参数调优 |
| `faster_whisper_device` | enum | `'cuda'` | 运行设备 | 设置界面 | FasterWhisperASR | GPU/CPU 切换，影响速度 |
| `faster_whisper_vad_filter` | string | `True` | VAD 过滤开关 | 设置界面 | FasterWhisperASR | 影响断句边界检测 |
| `faster_whisper_vad_threshold` | range | `0.4` | VAD 阈值 | 设置界面 | FasterWhisperASR | 影响语音检测灵敏度 |
| `faster_whisper_vad_method` | enum | `VadMethodEnum.SILERO_V4` | VAD 方法 | 设置界面 | FasterWhisperASR | 参数调优 |
| `faster_whisper_ff_mdx_kim2` | string | `False` | 人声分离开关 | 设置界面 | FasterWhisperASR | 参数调优 |
| `faster_whisper_one_word` | string | `False` | 逐词时间戳 | 设置界面 | 多模块 | 参数调优 |
| `faster_whisper_prompt` | string | `''` | 初始提示词 | 设置界面 | FasterWhisperASR | 提高专有名词识别率 |
| **WhisperAPI** | | | | | | |
| `whisper_api_base` | string | `''` | API Base URL | 设置界面 | 多模块 | 参数调优 |
| `whisper_api_key` | string | `''` | API Key | 设置界面 | 多模块 | 参数调优 |
| `whisper_api_model` | enum | `''` | API 模型 | 设置界面 | 多模块 | 参数调优 |
| `whisper_api_prompt` | string | `''` | API 提示词 | 设置界面 | 多模块 | 参数调优 |
| **Subtitle** | | | | | | |
| `need_optimize` | string | `False` | 是否优化字幕 | 设置界面 | SubtitleOptimizer | 开启字幕纠错 |
| `need_translate` | string | `False` | 是否翻译字幕 | 设置界面 | LLMTranslator | 开启字幕翻译 |
| `need_split` | string | `False` | 是否语义断句 | 设置界面 | SubtitleSplitter | 生成词级时间戳 |
| `target_language` | enum | `TargetLanguage.SIMPLIFIED_CHINESE` | 目标语言 | 设置界面 | 多模块 | 参数调优 |
| `max_word_count_cjk` | range | `28` | 中文最大字数 | 设置界面 | 多模块 | 参数调优 |
| `max_word_count_english` | range | `20` | 英文最大单词数 | 设置界面 | 多模块 | 参数调优 |
| `custom_prompt_text` | string | `''` | 自定义提示词 | 设置界面 | LLMTranslator/SubtitleOptimizer | 固定术语/人名翻译 |
| **Video** | | | | | | |
| `soft_subtitle` | string | `False` | 软字幕开关 | 设置界面 | 多模块 | 参数调优 |
| `need_video` | string | `True` | 是否合成视频 | 设置界面 | 多模块 | 参数调优 |
| `video_quality` | enum | `VideoQualityEnum.MEDIUM` | 视频质量 | 设置界面 | VideoSynthesisThread | 影响输出视频体积/清晰度 |
| `use_subtitle_style` | string | `False` | 使用字幕样式 | 设置界面 | 多模块 | 参数调优 |
| **SubtitleStyle** | | | | | | |
| `subtitle_style_name` | string | `'default'` | 样式名称 | 设置界面 | 多模块 | 参数调优 |
| `subtitle_layout` | enum | `SubtitleLayoutEnum.TRANSLATE_ON_TOP` | 字幕布局 | 设置界面 | 多模块 | 参数调优 |
| `subtitle_preview_image` | string | `''` | 预览图片 | 设置界面 | 多模块 | 参数调优 |
| `subtitle_render_mode` | enum | `SubtitleRenderModeEnum.ROUNDED_BG` | 渲染模式 | 设置界面 | 多模块 | 参数调优 |
| **RoundedBgStyle** | | | | | | |
| `rounded_bg_font_name` | string | `'Noto Sans SC'` | 字体名称 | 设置界面 | 多模块 | 参数调优 |
| `rounded_bg_font_size` | range | `52` | 字体大小 | 设置界面 | 多模块 | 参数调优 |
| `rounded_bg_color` | string | `'#191919C8'` | 背景颜色 | 设置界面 | 多模块 | 参数调优 |
| `rounded_bg_text_color` | string | `'#FFFFFF'` | 文字颜色 | 设置界面 | 多模块 | 参数调优 |
| `rounded_bg_corner_radius` | range | `12` | 圆角半径 | 设置界面 | 多模块 | 参数调优 |
| `rounded_bg_padding_h` | range | `28` | 水平内边距 | 设置界面 | 多模块 | 参数调优 |
| `rounded_bg_padding_v` | range | `14` | 垂直内边距 | 设置界面 | 多模块 | 参数调优 |
| `rounded_bg_margin_bottom` | range | `60` | 底部边距 | 设置界面 | 多模块 | 参数调优 |
| `rounded_bg_line_spacing` | range | `10` | 行间距 | 设置界面 | 多模块 | 参数调优 |
| `rounded_bg_letter_spacing` | range | `0` | 字间距 | 设置界面 | 多模块 | 参数调优 |
| **Batch** | | | | | | |
| `batch_max_concurrent` | range | `1` | 最大并发任务数 | 设置界面 | 多模块 | 参数调优 |
| **Save** | | | | | | |
| `work_dir` | string | `WORK_PATH` | 工作目录 | 设置界面 | 多模块 | 参数调优 |
| `output_prefix` | string | `'妙妙'` | 输出文件前缀 | 设置界面 | 多模块 | 参数调优 |
| **MainWindow** | | | | | | |
| `micaEnabled` | string | `False` | Mica 效果 | 设置界面 | 多模块 | 参数调优 |
| `dpiScale` | enum | `'Auto'` | DPI 缩放 | 设置界面 | 多模块 | 参数调优 |
| `language` | enum | `Language.AUTO` | 界面语言 | 设置界面 | 多模块 | 参数调优 |
| **Update** | | | | | | |
| `checkUpdateAtStartUp` | string | `True` | 启动时检查更新 | 设置界面 | 多模块 | 参数调优 |
| **Cache** | | | | | | |
| `cache_enabled` | string | `True` | 缓存开关 | 设置界面 | CacheManager | 控制是否复用 ASR/LLM 结果 |