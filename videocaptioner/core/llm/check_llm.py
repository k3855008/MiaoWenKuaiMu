"""LLM 连接测试工具"""

from typing import Literal, Optional

from videocaptioner.core.llm.client import (
    create_httpx_client,
    is_local_base_url,
    normalize_base_url,
)


def _local_hint(base_url: str) -> str:
    """本地模型服务连不上时，给出更有指向性的排查提示。"""
    if is_local_base_url(base_url):
        return (
            " 若使用本地模型（Ollama / LM Studio），请确认服务已启动"
            "（Ollama 默认 localhost:11434），并检查是否开启了不绕过本地地址的系统代理。"
        )
    return ""


def check_llm_connection(
    base_url: str, api_key: str, model: str
) -> tuple[Literal[True], Optional[str]] | tuple[Literal[False], Optional[str]]:
    """测试 LLM API 连接

    使用指定的API设置与LLM进行对话测试。

    参数:
        base_url: API 基础 URL
        api_key: API 密钥
        model: 模型名称

    返回:
        (是否成功, Error output或AI助手的回复)
    """
    import openai  # 延迟导入（启动提速），需在 try 之前以便 except 子句可用

    try:
        # 创建OpenAI客户端并发送请求到API
        base_url = normalize_base_url(base_url)
        api_key = api_key.strip()
        # 说明：
        # 1) max_retries=0 —— 这是"连通性测试"，SDK 默认会自动重试 2 次，
        #    配合 timeout=60 最坏要等 3×60=180s 才返回，是"点了检查半天
        #    没反应"的主因之一。
        # 2) http_client —— 回环地址直连，避免系统代理拖慢本地模型。
        response = openai.OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=60,
            max_retries=0,
            http_client=create_httpx_client(),
        ).chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": 'Just respond with "Hello!"'},
            ],
            timeout=60,
        )
        return True, response.choices[0].message.content
    except openai.APITimeoutError:
        return (
            False,
            "Request Timeout. The model took too long to respond. "
            "Please check the model name or try again."
            + (
                " 本地模型首次加载可能较慢，可稍后重试。"
                if is_local_base_url(base_url)
                else ""
            ),
        )
    except openai.APIConnectionError:
        return (
            False,
            "API Connection Error. Please check your network or VPN."
            + _local_hint(base_url),
        )
    except openai.RateLimitError as e:
        return False, "Rate Limit Error: " + str(e)
    except openai.AuthenticationError:
        return False, "Authentication Error. Please check your API key."
    except openai.NotFoundError:
        return False, "URL Not Found Error. Please check your Base URL." + (
            " 本地模型请确认模型名已下载且拼写一致。"
            if is_local_base_url(base_url)
            else ""
        )
    except openai.OpenAIError as e:
        return False, "OpenAI Error: " + str(e)
    except Exception as e:
        return False, str(e)


def get_available_models(base_url: str, api_key: str) -> list[str]:
    """获取可用的模型列表

    参数:
        base_url: API 基础 URL
        api_key: API 密钥

    返回:
        模型ID列表，按优先级排序
    """
    import openai  # 延迟导入（启动提速）

    try:
        base_url = normalize_base_url(base_url)
        # 创建OpenAI客户端并获取模型列表。
        # 超时从 5s 放宽到 10s：本地服务在加载中时 /models 也可能响应较慢，
        # 过短会导致模型下拉框永远拉不到列表（却看不出失败原因）。
        # 同样关闭重试，避免失败时被放大。
        models = openai.OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=10,
            max_retries=0,
            http_client=create_httpx_client(),
        ).models.list()

        # 去除非文本模型
        non_text_models = (
            "tts",
            "transcribe",
            "realtime",
            "embedding",
            "vision",
            "audio",
            "search",
            "text-",
            "image",
            "audio",
            "whisper",
            "gpt-3.5",
            "gpt-4-",
        )
        models = [
            model
            for model in models
            if not any(keyword in model.id.lower() for keyword in non_text_models)
        ]

        # 根据不同模型设置权重进行排序
        def get_model_weight(model_name: str) -> int:
            model_name = model_name.lower()
            if model_name.startswith(("gpt-5", "claude-4", "gemini-2", "gemini-3")):
                return 10
            elif model_name.startswith(("gpt-4")):
                return 5
            elif model_name.startswith(("deepseek", "glm", "qwen", "doubao")):
                return 3
            return 0

        sorted_models = sorted(
            [model.id for model in models], key=lambda x: (-get_model_weight(x), x)
        )
        return sorted_models
    except Exception:
        return []
