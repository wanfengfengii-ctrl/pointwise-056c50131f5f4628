"""游程编解码与 V1 裸页判定的针对性单测。"""

import unittest

from filmnote.codec import (
    _rle_expand_len, encode_rle, RAW_PAYLOAD, build_row_page,
    validate_row_page, is_bare_v1,
)


def _emit(v, k, acc, nb, buf):
    for j in range(k):
        if (v >> j) & 1:
            acc |= 1 << nb
        nb += 1
        if nb == 8:
            buf.append(acc)
            acc = 0
            nb = 0
    return acc, nb, buf


def _pack(runs):
    buf = bytearray()
    acc = nb = 0
    for count, value in runs:
        acc, nb, buf = _emit(count, 9, acc, nb, buf)
        acc, nb, buf = _emit(value, 8, acc, nb, buf)
    if nb:
        buf.append(acc)
    return bytes(buf)


class RleTests(unittest.TestCase):
    def test_valid_expansion(self):
        payload = encode_rle([(511, 3)] * 7 + [(491, 10)])
        self.assertEqual(_rle_expand_len(payload), RAW_PAYLOAD)

    def test_zero_count_rejected(self):
        self.assertEqual(_rle_expand_len(_pack([(0, 9)])), -1)

    def test_overshoot_rejected(self):
        self.assertEqual(_rle_expand_len(_pack([(511, 1)] * 9)), -1)

    def test_truncated_rejected(self):
        good = encode_rle([(511, 3)] * 7 + [(491, 10)])
        self.assertEqual(_rle_expand_len(good[:-1]), -1)

    def test_wrong_total_rejected(self):
        self.assertEqual(_rle_expand_len(_pack([(500, 3), (499, 4)])), -1)

    def test_count_511_accepted(self):
        self.assertEqual(
            _rle_expand_len(encode_rle([(511, 9)] * 7 + [(491, 2)])),
            RAW_PAYLOAD,
        )


class BareV1Tests(unittest.TestCase):
    def test_bare_and_non_bare_detection(self):
        run_id = bytes(range(16))
        payload = encode_rle([(511, 3)] * 7 + [(491, 10)])
        page = build_row_page(7, run_id, payload)
        self.assertTrue(is_bare_v1(page, len(payload)))
        # 在 CRC 之后写一个非零字节即不再是裸页
        tampered = bytearray(page)
        tampered[-1] = 0xAB
        self.assertFalse(is_bare_v1(bytes(tampered), len(payload)))
        # 裸页仍是合法行页
        self.assertIsNotNone(validate_row_page(page, 7))


if __name__ == "__main__":
    unittest.main(verbosity=2)
