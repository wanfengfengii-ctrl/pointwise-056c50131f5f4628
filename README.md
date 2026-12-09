# filmnote

4KiB 页卡上的 FN01 加注与逐行冷查库。油膜复核员把 192 份 1280B 注签
单遍写入旧卡行页 CRC 之后的余区，并在末页提交索引；旧机重录某行为
V1 裸页后，只要行号、测次号未变，仍能按行取回原注签。

## 接口

```python
from filmnote import add, label

add(d, chunks)      # -> bool，单遍消费 <=4KiB 字节片
label(d, i)         # -> bytes(1280) | None，冷查行 i 的原注签
```

- `d.read(i)` / `d.write(i, b)`：整页 4096B，共 193 页（页 0..192）。
- 坏标识、截断、CRC 错、尾随字节、旧页坏一律 `False` 且不提交索引，
  原卡可再收；好件返回 `True`。
- `label` 每次冷查至多 3 次页读（要求 ≤5），无跨调用缓存；越界行号
  抛 `ValueError`，未验收/坏页/测次号变化返回 `None`。

二进制约定（LC01 行页、FN01 来件、FNIX 索引、游程压缩、V1 裸页）见
[FORMAT.md](FORMAT.md)。

## 目录

| 路径 | 作用 |
|---|---|
| `filmnote/codec.py` | 行页/CRC/游程编解码与 V1 裸页判定 |
| `filmnote/placement.py` | 注签落位（贪心 + 交换兜底，不落本行页） |
| `filmnote/add.py` | 单遍流式加注，末页 FNIX 提交 |
| `filmnote/label.py` | 逐行冷查（3 次页读） |
| `tests/card.py` | 匿名 mmap 卡设备（独立于 Python 堆） |
| `tests/fixture.py` | 种子 9173 备料：192 行旧卡 + FN01 来件 |
| `tests/test_*.py` | 24 项回归 |
| `demo.py` | 拒件 / 续收 / 重录读回实演 |

## 运行

```bash
python3 -B -m unittest discover -s tests   # 核错，失败非零退出
python3 -B demo.py                          # 业务实演
```

## 内存预算

卡页存于匿名 `mmap`（不计入 Python 堆）。在备料导入后用
`tracemalloc` 计量“加注 + 192 行逐行冷查”的库自身堆峰值增量，
实测约 49–52 KiB，预算上限 128 KiB。
