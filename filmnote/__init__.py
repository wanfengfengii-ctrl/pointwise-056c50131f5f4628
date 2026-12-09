"""filmnote：4KiB 页卡 FN01 加注与逐行冷查库。

公开接口：
  add(d, chunks) -> bool   单遍收片加注
  label(d, i)   -> bytes|None  按行冷查原注签
存储扩展格式见同仓 FORMAT.md。
"""

from .add import add
from .label import label

__all__ = ["add", "label"]
__version__ = "1.0.0"
