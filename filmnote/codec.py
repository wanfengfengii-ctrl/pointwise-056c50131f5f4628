"""filmnote 卡格式底层编解码（无状态工具，仅使用堆内存）。

卡页为 4KiB（4096B），行页自页首起的记录布局为：

    偏移 0   : u32 小端魔数 LC01 == 0x3130434C
    偏移 4   : u16 小端行号
    偏移 6   : 16B 测次号
    偏移 22  : u16 小端载长
    偏移 24  : 载荷（载长字节）
    之后     : u32 小端 CRC32，覆盖此前全部字节
    CRC 之后 : 页余区（加注时存注签，或全零）

载长 == 4068 表示原样载荷；否则为游程压缩载荷：每游程为 9 位正
次数后接 8 位值，全部位流低位列先（LSB-first），仅在字节边界补零，
展开后恰为 4068B。
"""

import zlib

PAGE_SIZE = 4096
PAGE_COUNT = 193
HEADER_SIZE = 24
CRC_SIZE = 4
MAGIC = b"LC01"
INDEX_MAGIC = b"FNIX"
INCOMING_MAGIC = b"FN01"
LABEL_SIZE = 1280
LABELS = 192
RAW_PAYLOAD = 4068
MAX_RUN_COUNT = 511  # 9 位正次数：1..511

# 页余区阈值（CRC 之后的可用字节数）
ROOM_HIGH = 3968
ROOM_LOW = 2688
HIGH_CAP = ROOM_HIGH // LABEL_SIZE   # 3
LOW_CAP = ROOM_LOW // LABEL_SIZE     # 2

# 来件总长：FN01 + 192*1280 注签 + u32 CRC32
MESSAGE_SIZE = 4 + LABELS * LABEL_SIZE + 4
INDEX_PAGE = PAGE_COUNT - 1  # 192，初零末页


def validate_row_page(page, expected_row):
    """校验一个行页，返回 (测次号 bytes, 载长)；不合法返回 None。"""
    if len(page) != PAGE_SIZE or page[:4] != MAGIC:
        return None
    row = int.from_bytes(page[4:6], "little")
    if row != expected_row:
        return None
    run_id = bytes(page[6:22])  # 独立副本，避免与整页缓冲共享生命周期
    plen = int.from_bytes(page[22:24], "little")
    end = HEADER_SIZE + plen
    if end + CRC_SIZE > PAGE_SIZE or plen == 0:
        return None
    stored_crc = int.from_bytes(page[end:end + CRC_SIZE], "little")
    if zlib.crc32(page[:end]) & 0xFFFFFFFF != stored_crc:
        return None
    if plen == RAW_PAYLOAD:
        return run_id, plen
    # 压缩载长：位流解码后必须恰为 4068B，游程均为正次数，补零为零
    if _rle_expand_len(page[HEADER_SIZE:end]) != RAW_PAYLOAD:
        return None
    return run_id, plen


def _rle_expand_len(bitstream):
    """校验 LSB-first 游程位流，返回展开长度；任何非法返回 -1。"""
    nbits = len(bitstream) * 8
    pos = 0
    total = 0

    def read_bits(k):
        nonlocal pos
        v = 0
        for j in range(k):
            if pos >= nbits:
                return None
            byte = bitstream[pos >> 3]
            if byte & (1 << (pos & 7)):
                v |= 1 << j
            pos += 1
        return v

    while pos < nbits:
        count = read_bits(9)
        if count is None or count == 0:
            return -1
        val = read_bits(8)
        if val is None:
            return -1
        total += count
        if total > RAW_PAYLOAD:
            return -1
    # 位流必须在字节边界结束（构造时仅补零至字节边界，故恒成立），
    # 且总展开长度恰为 4068。
    if total != RAW_PAYLOAD:
        return -1
    return total


def is_bare_v1(page, plen):
    """V1 裸页判定：CRC 字节之后到页尾全为零。调用方需先确认页合法。"""
    tail = HEADER_SIZE + plen + CRC_SIZE
    return not any(page[tail:])


def build_row_page(row, run_id, payload):
    """测试/造数用：由载荷构造合法行页（尾区全零）。"""
    if len(run_id) != 16:
        raise ValueError("run id must be 16 bytes")
    plen = len(payload)
    page = bytearray(PAGE_SIZE)
    page[:4] = MAGIC
    page[4:6] = row.to_bytes(2, "little")
    page[6:22] = run_id
    page[22:24] = plen.to_bytes(2, "little")
    page[24:24 + plen] = payload
    crc = zlib.crc32(bytes(page[:24 + plen])) & 0xFFFFFFFF
    page[24 + plen:28 + plen] = crc.to_bytes(4, "little")
    return bytes(page)


def encode_rle(runs):
    """测试/造数用：把 (次数, 值) 游程序列编码为 LSB-first 压缩载荷。"""
    buf = bytearray()
    acc = 0
    nbits = 0
    total = 0
    for count, value in runs:
        if not (1 <= count <= MAX_RUN_COUNT) or not (0 <= value <= 255):
            raise ValueError("bad run")
        total += count
        for k in range(9):
            if (count >> k) & 1:
                acc |= 1 << nbits
            nbits += 1
            if nbits == 8:
                buf.append(acc)
                acc = 0
                nbits = 0
        for k in range(8):
            if (value >> k) & 1:
                acc |= 1 << nbits
            nbits += 1
            if nbits == 8:
                buf.append(acc)
                acc = 0
                nbits = 0
    if total != RAW_PAYLOAD:
        raise ValueError("runs must expand to exactly 4068 bytes")
    if nbits:  # 仅补零至字节边界
        buf.append(acc)
    return bytes(buf)


def room_of(plen):
    """给定载长，返回 CRC 之后的页余字节数。"""
    return PAGE_SIZE - (HEADER_SIZE + plen + CRC_SIZE)
