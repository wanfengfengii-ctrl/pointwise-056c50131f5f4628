"""filmnote 实演入口：拒件 -> 续收 -> 重录读回。

用法：python3 -B demo.py
场景：
  1. 受控拒件：坏标识 / 截断 / CRC 错 / 尾随 / 旧页坏，均返回 False 且无注签；
  2. 续收：拒件后原卡可再收同一份好件，加注成功；
  3. 重录读回：某原样行页被 V1 裸页重录（行号/测次号不变），仍返原注签；
     改测次号则返 None。
全程打印真实处理结果，并复核冷查页读次数与堆峰值。
"""

import tracemalloc

from filmnote import add, label
from filmnote.codec import LABELS, RAW_PAYLOAD, HEADER_SIZE, build_row_page
from tests.card import Card
from tests.fixture import build_fixture, iter_chunks


def fresh_card(pages):
    card = Card()
    for i, page in enumerate(pages):
        card.write(i, page)
    return card


def main():
    pages, labels, message, _ = build_fixture()
    print("=" * 68)
    print("备料：种子 9173，192 行旧卡 + FN01 来件（%d 字节）" % len(message))
    print("=" * 68)

    # ---- 场景 1：受控拒件（每种都在新卡上演示，互不污染）----
    print("\n[场景 1] 受控拒件（应全部 False，且 label 为 None）")
    cases = []

    card = fresh_card(pages)
    cases.append(("坏标识 FN01->XXXX",
                  add(card, iter_chunks(b"XXXX" + message[4:])), label(card, 0)))

    card = fresh_card(pages)
    cases.append(("截断（缺末 7 字节）",
                  add(card, iter_chunks(message[:-7], 2048)), label(card, 0)))

    card = fresh_card(pages)
    bad_crc = bytearray(message)
    bad_crc[100] ^= 0xFF
    cases.append(("CRC 错",
                  add(card, iter_chunks(bytes(bad_crc))), label(card, 0)))

    card = fresh_card(pages)
    cases.append(("尾随 1 字节",
                  add(card, iter_chunks(message + b"\x00")), label(card, 0)))

    card = fresh_card(pages)
    broken = bytearray(pages[10])
    broken[30] ^= 0x01
    card.write(10, bytes(broken))
    cases.append(("旧页坏（页 10 CRC 失配）",
                  add(card, iter_chunks(message)), label(card, 0)))

    for name, ok, first_label in cases:
        print(f"  - {name:24s} add={ok!s:<6} label(0)={first_label}")
    assert all(ok is False and lab is None for _, ok, lab in cases)

    # ---- 场景 2：拒件后续收同一份好件 ----
    print("\n[场景 2] 拒件后原卡续收好件")
    card = fresh_card(pages)
    rejected = bytearray(message)
    rejected[50] ^= 0xFF
    first = add(card, iter_chunks(bytes(rejected), 3000))
    second = add(card, iter_chunks(message, 4096))
    print(f"  第一次（坏件）add={first}；第二次（好件）add={second}")
    assert first is False and second is True
    card.reset_counters()
    max_reads = 0
    for i in range(LABELS):
        before = card.read_count
        got = label(card, i)
        max_reads = max(max_reads, card.read_count - before)
        assert got == labels[i], f"行 {i} 注签读回不一致"
    print(f"  192 行注签逐行冷查全部读回正确；单次冷查最多页读 {max_reads} 次（上限 5）")

    # ---- 场景 3：V1 裸页重录读回 ----
    print("\n[场景 3] 旧机重录一行（V1 裸页），其余行仍返原注签")
    row = 150
    page = card.read(row)
    run_id = bytes(page[6:22])
    payload = bytes(page[HEADER_SIZE:HEADER_SIZE + RAW_PAYLOAD])
    bare = build_row_page(row, run_id, payload)  # CRC 之后全零
    tail_zero = all(b == 0 for b in bare[HEADER_SIZE + RAW_PAYLOAD + 4:])
    card.write(row, bare)
    got = label(card, row)
    print(f"  行 {row} 重录为 V1 裸页（CRC 后全零={tail_zero}），"
          f"行号/测次号不变 -> label 返原签={got == labels[row]}")
    assert got == labels[row]
    # 其它行不受影响
    assert label(card, 0) == labels[0] and label(card, 191) == labels[191]
    print("  相邻行 0 与 191 仍正确返回各自原注签")

    # 改测次号重录 -> None
    other = build_row_page(row, bytes(range(16)), payload)
    card.write(row, other)
    print(f"  同一行改测次号重录 -> label={label(card, row)}（应为 None）")
    assert label(card, row) is None

    # ---- 内存预算复核 ----
    print("\n[预算] tracemalloc 堆峰值增量（卡页在匿名 mmap，不计入 Python 堆）")
    card2 = fresh_card(pages)
    tracemalloc.start()
    try:
        _, base = tracemalloc.get_traced_memory()
        add(card2, iter_chunks(message, 4096))
        for i in range(LABELS):
            label(card2, i)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    delta_kib = (peak - base) / 1024
    print(f"  加注 + 逐行冷查堆峰值增量 = {delta_kib:.1f} KiB（预算 128 KiB）")
    assert peak - base <= 128 * 1024
    card2.close()

    print("\n全部场景通过。")


if __name__ == "__main__":
    main()
