"""pytest 共享配置

确保无论从哪个目录运行 pytest，项目根目录都在 sys.path 中，
`videocaptioner` 包可正常导入。
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))