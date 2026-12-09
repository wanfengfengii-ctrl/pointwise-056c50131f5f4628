"""filmnote.label：按行冷查原注签。

每次调用不使用任何跨调用缓存，自卡上冷读：
  1. 末页 FNIX 索引（1 次页读）；
  2. 目标行页，验收并核对测次号（1 次页读）；
  3. 注签所在容器页，验收后从余区取回（1 次页读）。
共至多 3 次页读（要求至多 5 次）。越界行号抛 ValueError。

判定规则（见 FORMAT.md）：
  - 目标行页合法且测次号与索引一致即认账；V1 裸页（CRC 后全零）因
    行号、测次号不变同样认账，按行返回原注签；
  - 坏目标页、测次号变化、未验收（无合法索引）一律 None。
"""

import zlib

from .codec import (
    PAGE_SIZE, LABELS, LABEL_SIZE, INDEX_PAGE, HEADER_SIZE, CRC_SIZE,
    validate_row_page,
)

# 表项 20B：container(2)+offset(2)+run_id(16)，按行号顺序排列
ENTRY_SIZE = 20
INDEX_HEADER = 8


def label(d, i):
    if not isinstance(i, int) or i < 0 or i >= LABELS:
        raise ValueError(f"row {i!r} out of range 0..{LABELS - 1}")

    entry = _read_index_entry(d.read(INDEX_PAGE), i)
    if entry is None:
        return None  # 未验收 / 索引损坏
    container, offset, run_id0 = entry

    # 目标行页：坏页或测次号变化 => None（V1 裸页行号/测次号不变，通过）
    result = validate_row_page(d.read(i), i)
    if result is None or result[0] != run_id0:
        return None

    # 容器页：必须仍是合法行页，槽位仍在页内且非全零（裸页清零可检出）
    cpage = d.read(container)
    if validate_row_page(cpage, container) is None:
        return None
    start = HEADER_SIZE + _container_plen(cpage) + CRC_SIZE + offset
    if start + LABEL_SIZE > PAGE_SIZE:
        return None
    out = bytes(cpage[start:start + LABEL_SIZE])
    if len(out) != LABEL_SIZE or not any(out):
        return None
    return out


def _container_plen(page):
    return int.from_bytes(page[22:24], "little")


def _read_index_entry(index_page, row):
    """校验 FNIX 索引并取出 row 的表项；任何损坏返回 None。"""
    if len(index_page) != PAGE_SIZE or index_page[:4] != b"FNIX":
        return None
    count = int.from_bytes(index_page[4:6], "little")
    if count != LABELS:
        return None
    entries_end = INDEX_HEADER + count * ENTRY_SIZE
    stored = int.from_bytes(index_page[entries_end:entries_end + 4], "little")
    if zlib.crc32(bytes(index_page[:entries_end])) & 0xFFFFFFFF != stored:
        return None
    p = INDEX_HEADER + row * ENTRY_SIZE
    container = int.from_bytes(index_page[p:p + 2], "little")
    offset = int.from_bytes(index_page[p + 2:p + 4], "little")
    run_id = bytes(index_page[p + 4:p + 20])
    if container >= LABELS or offset % LABEL_SIZE != 0:
        return None
    return container, offset, run_id
