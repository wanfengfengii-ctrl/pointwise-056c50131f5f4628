"""种子 9173 的题装备料：造 192 行旧卡与 FN01 来件。

页余分布严格按题意（游程 17 位/段，载长取 17 的倍数）：
  行 0..71  载长 85   -> 余 3979B（>=3968，容 3 签）
  行 72..131 载长 1377 -> 余 2687B（>=2688，容 2 签）
  行 132..191 载长 4068 -> 余 0B（原样页，裸页重录场景使用）
注签为 Random(9173).randbytes(1280) 顺序 192 份。
"""

import random
import zlib

from filmnote.codec import (
    LABELS, LABEL_SIZE, RAW_PAYLOAD, build_row_page, encode_rle,
    INCOMING_MAGIC,
)

SEED = 9173


def _rle_payload_for(plen, rng):
    """构造解码后恰为 4068B、压缩后恰为 plen 字节的游程载荷。"""
    # 每位流字节承载 (9+8)*k 位；plen 字节对应 k 个完整游程。
    k = plen * 8 // 17
    runs = []
    rem = RAW_PAYLOAD
    for j in range(k):
        if j == k - 1:
            count = rem
        else:
            upper = min(511, rem - (k - 1 - j))
            count = rng.randint(1, upper)
        rem -= count
        runs.append((count, rng.randrange(256)))
    payload = encode_rle(runs)
    assert len(payload) == plen
    return payload


def build_fixture():
    rng = random.Random(SEED)
    labels = [bytes(rng.randbytes(LABEL_SIZE)) for _ in range(LABELS)]

    pages = []
    plens = []
    for i in range(LABELS):
        run_id = rng.randbytes(16)
        if i < 72:
            plen = 85
            payload = _rle_payload_for(plen, rng)
        elif i < 132:
            plen = 1377
            payload = _rle_payload_for(plen, rng)
        else:
            plen = RAW_PAYLOAD
            payload = bytes(rng.randbytes(RAW_PAYLOAD))
        pages.append(build_row_page(i, run_id, payload))
        plens.append(plen)

    body = INCOMING_MAGIC + b"".join(labels)
    message = body + (zlib.crc32(body) & 0xFFFFFFFF).to_bytes(4, "little")
    return pages, labels, message, plens


def iter_chunks(message, size=4096):
    for i in range(0, len(message), size):
        yield message[i:i + size]
