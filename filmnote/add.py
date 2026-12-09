"""filmnote.add：油膜复核单遍加注。

add(d, chunks) 单遍消费若干 <=4KiB 的来件字节片：
  - 先验收 192 个行页（坏页直接 False，卡不改动）；
  - 流式解析 FN01 来件，注签按容器页聚合，每页只读一次、攒满后一次
    写回其 CRC 之后的余区（保留各行至 CRC 的全部字节）；
  - 坏标识、截断、CRC 错、尾随字节一律 False 且不提交索引，原卡可再收；
  - 全部通过后在末页写入 FNIX 索引作为唯一提交点，返回 True。

内存上仅持有：流缓冲（<= 单片 4KiB + 1280 残片）、当前容器页（4KiB）、
每容器待写注签（至多 3 个 1280B）与小索引表，峰值增量远低于 128KiB。
"""

import zlib

from .codec import (
    PAGE_SIZE, HEADER_SIZE, CRC_SIZE,
    INCOMING_MAGIC, LABEL_SIZE, LABELS, MESSAGE_SIZE, INDEX_PAGE,
    validate_row_page,
)
from .placement import plan_slots


def add(d, chunks):
    # 1) 验收全部旧行页（仅读，不写）
    run_ids = [None] * LABELS
    plens = [0] * LABELS
    for i in range(LABELS):
        result = validate_row_page(d.read(i), i)
        if result is None:
            return False
        run_ids[i] = bytes(result[0])  # 独立拷贝
        plens[i] = result[1]

    # 2) 预分配注签落位（不落本行页）
    try:
        slots = plan_slots(plens)
    except RuntimeError:
        return False
    # 每个容器页最后一个注签所在行号；该行到达即可落盘，
    # 使任意时刻至多驻留一个容器页缓冲。
    container_last_row = {}
    for row, (container, _) in enumerate(slots):
        container_last_row[container] = row

    def room_start(page_no):
        return HEADER_SIZE + plens[page_no] + CRC_SIZE

    # 容器页写缓存：同一容器的注签先在内存聚合，每页只读/写一次
    pending = {}     # container -> bytearray 页缓冲

    def stage_label(row, label):
        container, offset = slots[row]
        buf = pending.get(container)
        if buf is None:
            buf = bytearray(d.read(container))
            pending[container] = buf
        start = room_start(container) + offset
        buf[start:start + LABEL_SIZE] = label

    def flush_container(container):
        buf = pending.pop(container, None)
        if buf is not None:
            d.write(container, buf)  # 设备负责固化，避免库内再复制整页

    # 3) 单遍流式收片（缓冲不超过单片 + 一个注签残片）
    crc = 0
    buf = bytearray()
    pos = 0
    stage = 0  # 0=魔数 1=注签 2=尾CRC 3=完成
    label_idx = 0
    label_acc = bytearray()
    tail_crc = bytearray()
    total = 0
    ok = True

    for chunk in chunks:
        if not isinstance(chunk, (bytes, bytearray)):
            ok = False
            break
        total += len(chunk)
        if total > MESSAGE_SIZE:
            ok = False  # 尾随字节
            break
        buf.extend(chunk)

        while ok:
            if stage == 0:
                if len(buf) - pos < 4:
                    break
                magic = bytes(buf[pos:pos + 4])
                if magic != INCOMING_MAGIC:
                    ok = False  # 坏标识
                    break
                crc = zlib.crc32(magic, crc)
                pos += 4
                stage = 1
            elif stage == 1:
                avail = len(buf) - pos
                if avail == 0:
                    break
                need = LABEL_SIZE - len(label_acc)
                take = min(need, avail)
                piece = bytes(buf[pos:pos + take])
                label_acc.extend(piece)
                crc = zlib.crc32(piece, crc)
                pos += take
                if len(label_acc) == LABEL_SIZE:
                    stage_label(label_idx, bytes(label_acc))
                    finished_row = label_idx
                    label_idx += 1
                    label_acc.clear()
                    # 该容器页的最后一个注签到达即落盘，缩小驻留
                    container = slots[finished_row][0]
                    if container_last_row[container] == finished_row:
                        flush_container(container)
                    if label_idx == LABELS:
                        stage = 2
            elif stage == 2:
                avail = len(buf) - pos
                if avail == 0:
                    break
                need = 4 - len(tail_crc)
                take = min(need, avail)
                tail_crc.extend(buf[pos:pos + take])
                pos += take
                if len(tail_crc) == 4:
                    stage = 3
            else:  # stage == 3：完整消息已消费，剩余字节即尾随
                if len(buf) - pos > 0:
                    ok = False
                break

        if pos:
            del buf[:pos]
            pos = 0
        if not ok:
            break

    if not ok or stage != 3 or label_idx != LABELS or len(tail_crc) != 4:
        return False  # 截断或结构错误；索引未提交，原卡可再收

    if (crc & 0xFFFFFFFF) != int.from_bytes(tail_crc, "little"):
        return False  # CRC 错

    # 4) 落盘仍驻留的容器页，再提交 FNIX 索引（见 FORMAT.md）
    for container in list(pending.keys()):
        flush_container(container)

    # 表项 20B（按行号顺序，故不存 row）：container(2)+offset(2)+run_id(16)
    index = bytearray(PAGE_SIZE)
    index[:4] = b"FNIX"
    index[4:6] = LABELS.to_bytes(2, "little")
    p = 8
    for row in range(LABELS):
        container, offset = slots[row]
        index[p:p + 2] = container.to_bytes(2, "little")
        index[p + 2:p + 4] = offset.to_bytes(2, "little")
        index[p + 4:p + 20] = run_ids[row]
        p += 20
    digest = zlib.crc32(bytes(index[:p])) & 0xFFFFFFFF
    index[p:p + 4] = digest.to_bytes(4, "little")
    d.write(INDEX_PAGE, index)
    return True
