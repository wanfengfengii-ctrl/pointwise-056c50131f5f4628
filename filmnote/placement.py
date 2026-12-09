"""注签落位分配：把 192 个 1280B 注签分配到各页余区。

规则：注签只能写在行页 CRC 之后的余区；任一行的注签不得落在该行
自身所在页（V1 裸页重录会清零该页尾区）。分配只读取载长，不碰卡。
"""

from .codec import LABELS, LABEL_SIZE, HIGH_CAP, LOW_CAP, room_of, ROOM_HIGH, ROOM_LOW


def plan_slots(plens):
    """根据各行载长返回每行注签的 (容器页号, 余区相对偏移)。

    偏移相对于 CRC 之后的页余区起点；每个容器页的已占字节数即下一个
    注签的相对偏移。
    """
    slots = [None] * LABELS
    used = {}

    def capacity(page):
        room = room_of(plens[page])
        if room >= ROOM_HIGH:
            return HIGH_CAP
        if room >= ROOM_LOW:
            return LOW_CAP
        return 0

    for row in range(LABELS):
        target = _find_container(slots, used, capacity, row, plens)
        page, offset = target
        slots[row] = (page, offset)
        used[page] = offset + LABEL_SIZE
    return slots


def _find_container(slots, used, capacity, row, plens):
    """为 row 找一个有余量且不等于 row 的容器；找不到则交换兜底。"""
    first = _scan(slots, used, capacity, row, plens, exclude=row)
    if first is not None:
        return first
    # 兜底：找一个容量已满、但与 row 不同的容器 c；c 中必有某行 r
    # 与 row 不同（容量 >=2），把 r 改放到 row 页，row 占用 r 的槽位。
    for c in range(LABELS):
        if c == row or capacity(c) == 0:
            continue
        occ = [r for r, s in enumerate(slots) if s is not None and s[0] == c]
        if len(occ) < capacity(c):
            continue  # 未满则上面的扫描本应命中
        for r in occ:
            if r == row or r == c:
                continue
            if used.get(row, 0) + LABEL_SIZE <= room_of(plens[row]):
                # r 迁到 row 页余区；row 接管 r 在 c 页的槽位
                r_slot = slots[r]
                slots[r] = (row, used.get(row, 0))
                used[row] = used.get(row, 0) + LABEL_SIZE
                return r_slot
    raise RuntimeError("label placement failed: insufficient card room")


def _scan(slots, used, capacity, row, plens, exclude):
    for page in range(LABELS):
        if page == exclude or capacity(page) == 0:
            continue
        offset = used.get(page, 0)
        count = offset // LABEL_SIZE
        if count < capacity(page):
            return page, offset
    return None
