"""filmnote 全量回归：验收、拒件、续收、重录读回、冷查与内存预算。"""

import tracemalloc
import unittest
import zlib

from filmnote import add, label
from filmnote.codec import (
    PAGE_SIZE, LABELS, LABEL_SIZE, RAW_PAYLOAD, MESSAGE_SIZE, INDEX_PAGE,
    HEADER_SIZE, CRC_SIZE, build_row_page, encode_rle, validate_row_page,
)
from tests.card import Card
from tests.fixture import build_fixture, iter_chunks, SEED


def load_card(card, pages):
    for i, page in enumerate(pages):
        card.write(i, page)


class FilmnoteTests(unittest.TestCase):
    def setUp(self):
        self.pages, self.labels, self.message, self.plens = build_fixture()

    def _fresh_card(self):
        card = Card()
        load_card(card, self.pages)
        return card

    # 1) 好件加注 + 逐行冷查读回 + 页读次数
    def test_good_message_and_cold_lookup(self):
        card = self._fresh_card()
        card.reset_counters()
        self.assertTrue(add(card, iter_chunks(self.message, 4096)))

        max_reads = 0
        for i in range(LABELS):
            card.reset_counters()
            got = label(card, i)
            self.assertEqual(got, self.labels[i], f"row {i} label mismatch")
            max_reads = max(max_reads, card.read_count)
        self.assertLessEqual(max_reads, 5)
        self.assertEqual(max_reads, 3)

    # 2) 行数据至 CRC 字节逐字节保留
    def test_row_bytes_preserved_through_crc(self):
        card = self._fresh_card()
        self.assertTrue(add(card, iter_chunks(self.message, 1024)))
        for i in range(LABELS):
            plen = self.plens[i]
            end = HEADER_SIZE + plen + CRC_SIZE
            self.assertEqual(card.read(i)[:end], self.pages[i][:end])

    # 3) 五类拒件：坏标识 / 截断 / CRC 错 / 尾随 / 旧页坏
    def test_reject_bad_magic(self):
        card = self._fresh_card()
        bad = b"XXXX" + self.message[4:]
        self.assertFalse(add(card, iter_chunks(bad)))
        self.assertIsNone(label(card, 0))  # 未提交，卡可再收

    def test_reject_truncated(self):
        card = self._fresh_card()
        self.assertFalse(add(card, iter_chunks(self.message[:-7], 2048)))
        self.assertIsNone(label(card, 0))

    def test_reject_bad_crc(self):
        card = self._fresh_card()
        bad = bytearray(self.message)
        bad[100] ^= 0xFF
        self.assertFalse(add(card, iter_chunks(bytes(bad), 4096)))
        self.assertIsNone(label(card, 0))

    def test_reject_trailing_bytes(self):
        card = self._fresh_card()
        bad = self.message + b"\x00"
        self.assertFalse(add(card, iter_chunks(bad, 4096)))
        self.assertIsNone(label(card, 0))

    def test_reject_bad_old_page(self):
        card = self._fresh_card()
        tampered = bytearray(self.pages[10])
        tampered[30] ^= 0x01  # 破坏载荷，CRC 不再匹配
        card.write(10, bytes(tampered))
        self.assertFalse(add(card, iter_chunks(self.message)))
        self.assertIsNone(label(card, 0))

    # 4) 拒件后原卡可再收好件（续收）
    def test_reaccept_after_rejection(self):
        card = self._fresh_card()
        bad = bytearray(self.message)
        bad[50] ^= 0xFF
        self.assertFalse(add(card, iter_chunks(bytes(bad), 3000)))
        self.assertTrue(add(card, iter_chunks(self.message, 4096)))
        for i in range(LABELS):
            self.assertEqual(label(card, i), self.labels[i])

    # 5) V1 裸页重录（原样页，CRC 后全零）：行号/测次号不变仍返原注签
    def test_v1_bare_rerecord_returns_original_label(self):
        card = self._fresh_card()
        self.assertTrue(add(card, iter_chunks(self.message)))
        row = 150
        page = card.read(row)
        run_id = bytes(page[6:22])
        payload = bytes(page[HEADER_SIZE:HEADER_SIZE + RAW_PAYLOAD])
        bare = build_row_page(row, run_id, payload)  # 尾区天然全零
        self.assertTrue(all(b == 0 for b in bare[HEADER_SIZE + RAW_PAYLOAD + 4:]))
        card.write(row, bare)
        self.assertEqual(label(card, row), self.labels[row])

    # 5b) 压缩行（非原样页）V1 裸页重录：行号/测次号不变仍返原注签
    def test_v1_bare_on_compressed_row(self):
        card = self._fresh_card()
        self.assertTrue(add(card, iter_chunks(self.message)))
        row = 30  # 载长 85 的压缩行
        page = card.read(row)
        run_id = bytes(page[6:22])
        # 重录为原样裸页（CRC 后全零），行号、测次号保持
        raw_payload = bytes([row & 0xFF]) * RAW_PAYLOAD
        bare = build_row_page(row, run_id, raw_payload)
        card.write(row, bare)
        self.assertEqual(label(card, row), self.labels[row])

    # 6) 重录改测次号 => None；坏目标页 => None；越界 => ValueError
    def test_rerecord_changed_run_id_returns_none(self):
        card = self._fresh_card()
        self.assertTrue(add(card, iter_chunks(self.message)))
        row = 160
        page = card.read(row)
        other_run = bytes(range(16))
        payload = bytes(page[HEADER_SIZE:HEADER_SIZE + RAW_PAYLOAD])
        card.write(row, build_row_page(row, other_run, payload))
        self.assertIsNone(label(card, row))

    def test_corrupted_target_page_returns_none(self):
        card = self._fresh_card()
        self.assertTrue(add(card, iter_chunks(self.message)))
        bad = bytearray(card.read(5))
        bad[24] ^= 0xFF
        card.write(5, bytes(bad))
        self.assertIsNone(label(card, 5))

    def test_out_of_range_raises(self):
        card = self._fresh_card()
        self.assertTrue(add(card, iter_chunks(self.message)))
        with self.assertRaises(ValueError):
            label(card, -1)
        with self.assertRaises(ValueError):
            label(card, LABELS)

    # 7) 未验收冷查为 None；碎片区任意切分都能正确解析
    def test_unaccepted_card_label_none(self):
        card = self._fresh_card()
        self.assertIsNone(label(card, 0))

    def test_arbitrary_chunk_splits(self):
        for chunk_size in (1, 7, 333, 1280, 4096):
            card = self._fresh_card()
            self.assertTrue(add(card, iter_chunks(self.message, chunk_size)))
            for i in (0, 1, 71, 72, 131, 132, 191):
                self.assertEqual(label(card, i), self.labels[i])

    # 8) tracemalloc 峰值增量 <=128KiB（备料导入后开始计量）
    # 卡页存于匿名 mmap（独立于 Python 堆），故测得的即库自身堆占用。
    def test_memory_budget(self):
        pages, labels, message, _ = build_fixture()
        card = Card()
        load_card(card, pages)
        tracemalloc.start()
        try:
            _, base_peak = tracemalloc.get_traced_memory()
            self.assertTrue(add(card, iter_chunks(message, 4096)))
            for i in range(LABELS):
                got = label(card, i)
                self.assertEqual(got, labels[i])
            _, end_peak = tracemalloc.get_traced_memory()
            delta = end_peak - base_peak
        finally:
            tracemalloc.stop()
        self.assertLessEqual(delta, 128 * 1024, f"heap peak delta {delta} bytes")

    # 9) 种子确定性
    def test_seed_determinism(self):
        _, labels_a, _, _ = build_fixture()
        _, labels_b, _, _ = build_fixture()
        self.assertEqual(labels_a, labels_b)
        self.assertEqual(len(labels_a[0]), LABEL_SIZE)
        self.assertEqual(SEED, 9173)


if __name__ == "__main__":
    unittest.main(verbosity=2)
