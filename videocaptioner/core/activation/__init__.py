"""开源社区版激活替身（由 scripts/export_public_source.py 写入导出仓库）。

本文件内容会替换导出仓库中的 videocaptioner/core/activation/__init__.py，
用于替代商业版的在线激活验证模块。商业版激活模块不在开源仓库内，
依 GPL-3.0 §6(b) 可按 NOTICE.md 中的方式索取其完整源代码。

社区版语义：全功能、无试用、无次数限制、无联网验证、无本地激活存储。
对外接口（常量、类、函数签名与返回结构）与商业版完全一致，
UI 层零改动即可运行。
"""

from enum import Enum

APP_NAME = "妙文快幕"

# 产品标识保留，便于配置体系兼容
PRODUCT_KEY = "miaowenkuaimu"

# 社区版无试用与免费次数概念
TRIAL_DAYS = 0
FREE_DAILY_USES = 0

# 社区版无购买页；「激活与授权」弹窗的购买按钮跳转上游开源项目
WEBSITE_URL = "https://github.com/WEIFENG2333/VideoCaptioner"

# 社区版固定机器码标识
MACHINE_CODE = "MiaoWenKuaiMu-community"


class ActivationStatus(Enum):
    """激活状态枚举（成员与商业版一致）"""

    ACTIVATED = "activated"
    TRIAL = "trial"
    FREE = "free"
    INVALID = "invalid"


class ActivationInfo:
    """激活信息（字段与商业版 validator.ActivationInfo 完全一致）"""

    def __init__(self):
        self.status = ActivationStatus.INVALID
        self.machine_code = ""
        self.expire_date = ""
        self.trial_days_left = 0
        self.free_uses_left = 0
        self.is_activated = False
        self.max_daily_uses = 0
        self.message = ""
        self.plan_type = ""  # permanent/yearly/monthly
        self.days_left = 0
        self.notice = ""

    def to_dict(self) -> dict:
        return {
            "status": self.status.value,
            "machine_code": self.machine_code,
            "expire_date": self.expire_date,
            "trial_days_left": self.trial_days_left,
            "free_uses_left": self.free_uses_left,
            "is_activated": self.is_activated,
            "max_daily_uses": self.max_daily_uses,
            "message": self.message,
            "plan_type": self.plan_type,
            "days_left": self.days_left,
            "notice": self.notice,
        }


def _community_info() -> ActivationInfo:
    info = ActivationInfo()
    info.status = ActivationStatus.ACTIVATED
    info.machine_code = MACHINE_CODE
    info.is_activated = True
    info.message = "开源社区版 · 全功能无限制"
    info.plan_type = "permanent"
    return info


def get_machine_code() -> str:
    return MACHINE_CODE


def check_activation() -> ActivationInfo:
    return _community_info()


def activate(activation_code: str) -> ActivationInfo:
    return _community_info()


def deactivate(machine_code: str):
    return None


def task_quota():
    """返回剩余可用次数；None 表示不限（与商业版已激活语义一致）"""
    return None


def consume_uses(n: int = 1):
    return None


class OnlineValidator:
    """社区版在线验证器：立即视为已验证，无后台线程、无网络请求。

    is_validated 初始即 True，使 ActivationDialog.attach_validator
    跳过轮询、直接刷新为已激活状态；启动流程因此不再弹激活窗。
    """

    def __init__(self):
        self.is_validated = True

    def start_background_validation(self, machine_code: str, activation_code: str = ""):
        return None

    def revalidate(self, machine_code: str, activation_code: str = ""):
        self.is_validated = True

    def wait_for_validation(self, timeout: float = 3.0):
        return None


def _load_activation_data(machine_code: str = "") -> dict:
    """与商业版 validator._load_activation_data 兼容：返回空数据字典"""
    return {}


__all__ = [
    "APP_NAME",
    "FREE_DAILY_USES",
    "PRODUCT_KEY",
    "TRIAL_DAYS",
    "WEBSITE_URL",
    "ActivationInfo",
    "ActivationStatus",
    "OnlineValidator",
    "activate",
    "check_activation",
    "consume_uses",
    "deactivate",
    "get_machine_code",
    "task_quota",
]
