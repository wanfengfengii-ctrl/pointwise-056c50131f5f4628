"""测试/演示用：仅由卡与堆构成的 193 页 4KiB 卡设备。

卡页存储放在匿名 mmap 中（独立于 Python 堆，tracemalloc 不计量），
对应题目“仅用卡与堆”里的持久卡介质；库自身只用 Python 堆。
read(i)/write(i, b) 均整页操作，另用读取计数核对冷查页读次数。
"""

import mmap

from filmnote.codec import PAGE_SIZE, PAGE_COUNT


class Card:
    def __init__(self):
        # 匿名、私有、可读写的零初始化内存，脱离 Python 分配器
        self._mem = mmap.mmap(-1, PAGE_SIZE * PAGE_COUNT)
        self.read_count = 0
        self.write_count = 0
        self._pages_view = memoryview(self._mem)

    def read(self, i):
        if not isinstance(i, int) or i < 0 or i >= PAGE_COUNT:
            raise ValueError(f"page {i!r} out of range")
        self.read_count += 1
        start = i * PAGE_SIZE
        # 返回独立 bytes，库不会借 memoryview 回写
        return bytes(self._pages_view[start:start + PAGE_SIZE])

    def write(self, i, b):
        if not isinstance(i, int) or i < 0 or i >= PAGE_COUNT:
            raise ValueError(f"page {i!r} out of range")
        if len(b) != PAGE_SIZE:
            raise ValueError("page write must be exactly 4096 bytes")
        self.write_count += 1
        start = i * PAGE_SIZE
        self._pages_view[start:start + PAGE_SIZE] = bytes(b)

    def reset_counters(self):
        self.read_count = 0
        self.write_count = 0

    def close(self):
        self._pages_view.release()
        self._mem.close()
