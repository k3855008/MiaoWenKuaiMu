"""Agent Loop 抽象基类

统一 校验→反馈→重试 流程，消除翻译/优化/断句三处重复代码。
"""

import json_repair
import re
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Tuple, TypeVar, Generic

from ..llm import call_llm
from ..utils.json_utils import extract_json

T_Input = TypeVar('T_Input')
T_Output = TypeVar('T_Output')


class BaseAgentLoop(Generic[T_Input, T_Output], ABC):
    """Agent Loop 抽象基类：统一 校验→反馈→重试 流程

    子类需实现三个抽象方法：
    - build_messages: 构建初始消息列表
    - validate: 验证响应有效性
    - parse_response: 解析并类型化响应

    使用示例：
        class MyAgentLoop(BaseAgentLoop[Dict[str, str], Dict[str, str]]):
            def build_messages(self, input_data):
                return [...]
            def validate(self, input_data, response):
                return True, ""
            def parse_response(self, text):
                return extract_json(text)

        result = MyAgentLoop(model="gpt-4o-mini").run(input_data)
    """

    def __init__(
        self,
        model: str,
        max_steps: int = 3,
        temperature: float = 0.3,
    ):
        """
        Args:
            model: LLM 模型名称
            max_steps: 最大重试轮数（默认 3，对应 MAX_AGENT_STEPS）
            temperature: 采样温度
        """
        self.model = model
        self.max_steps = max_steps
        self.temperature = temperature

    @abstractmethod
    def build_messages(self, input_data: T_Input) -> List[Dict[str, str]]:
        """构建初始消息列表

        Args:
            input_data: 输入数据

        Returns:
            消息列表，格式为 [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}]
        """
        pass

    @abstractmethod
    def validate(self, input_data: T_Input, response: Any) -> Tuple[bool, str]:
        """验证响应有效性

        Args:
            input_data: 原始输入数据
            response: 解析后的响应对象

        Returns:
            (是否通过验证, 错误信息/反馈文本)
        """
        pass

    @abstractmethod
    def parse_response(self, response_text: str) -> T_Output:
        """解析并类型化响应

        Args:
            response_text: LLM 返回的原始文本

        Returns:
            类型化后的响应对象

        Raises:
            ValueError: 解析失败
        """
        pass

    def run(self, input_data: T_Input) -> T_Output:
        """执行 Agent Loop 主流程

        流程：
        1. 构建初始消息
        2. 循环调用 LLM (最多 max_steps 轮)
        3. 解析响应 -> 验证 -> 通过则返回，失败则反馈重试
        4. 达到最大步数返回最后一次结果

        Args:
            input_data: 输入数据

        Returns:
            最终有效的响应对象

        Raises:
            ValueError: LLM 返回空结果或解析彻底失败
        """
        messages = self.build_messages(input_data)
        last_result = None

        for step in range(self.max_steps):
            response = call_llm(
                messages=messages,
                model=self.model,
                temperature=self.temperature,
            )
            response_text = response.choices[0].message.content
            if not response_text:
                raise ValueError("LLM 返回空结果")

            parsed = self.parse_response(response_text)
            last_result = parsed

            is_valid, error_msg = self.validate(input_data, parsed)
            if is_valid:
                return parsed

            # 验证失败，添加反馈到对话历史
            messages.append({"role": "assistant", "content": response_text})
            messages.append({
                "role": "user",
                "content": f"Error: {error_msg}\nFix the errors above and output ONLY a valid result."
            })

        # 达到最大步数，返回最后一次结果
        if last_result is None:
            raise ValueError(f"Agent Loop 失败：{self.max_steps} 轮均未产生有效结果")
        return last_result