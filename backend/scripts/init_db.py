"""在明确开启演示模式的独立新库初始化样本。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.bootstrap import initialize

if __name__ == "__main__":
    initialize()
    print("Demo database & knowledge index ready.")
