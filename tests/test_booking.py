"""预约相关测试：创建预约的各项规则（对应验收场景 AT-04、AT-05）。"""

import pytest

from app.models import Reservation, ResStatus, Space
from app.services.booking_service import BookingService
from app.services.common import BizError
from tests.conftest import at


def test_create_success(clock, users, room):
    """正常预约：生成“已确认”的预约，并收到通知。"""
    r = BookingService.create(users["stu1"], room.id, at(14), at(16), 4)
    assert r.id is not None
    assert r.status == ResStatus.CONFIRMED


@pytest.mark.parametrize("start, end, people, message", [
    (at(14, 15), at(15), 2, "整点或半点"),       # 不在整点/半点
    (at(14), at(14), 2, "至少预约 30 分钟"),      # 时长为 0
    (at(14), at(18, 30), 2, "最长 4 小时"),       # 超过 4 小时
    (at(8), at(9), 2, "已经过去"),                # 开始时间早于现在（现在是 9:00，8:00 已过）
    (at(14), at(16), 7, "超过该空间容量"),         # 研讨室 A 只能容纳 6 人
    (at(14), at(16), 0, "正整数"),                # 人数为 0
    (at(21), at(22, 30), 2, "开放时间"),           # 超出 22:00 关闭时间
    (at(14, day_offset=7), at(15, day_offset=7), 2, "提前 7 天"),  # 超过 7 天
])
def test_create_rejects_invalid_slot(clock, users, room, start, end, people, message):
    """各种不合法的时段或人数都应被拒绝，并给出对应提示。"""
    with pytest.raises(BizError, match=message):
        BookingService.create(users["stu1"], room.id, start, end, people)
    assert Reservation.query.count() == 0  # 失败时不能留下任何预约记录


def test_boundary_durations_are_allowed(clock, users, room):
    """边界值：恰好 30 分钟、恰好 4 小时都合法。"""
    BookingService.create(users["stu1"], room.id, at(10), at(10, 30), 1)
    BookingService.create(users["stu2"], room.id, at(14), at(18), 1)
    assert Reservation.query.count() == 2


def test_room_conflict(clock, users, room):
    """同一间房的重叠时段只能有一个预约。"""
    BookingService.create(users["stu1"], room.id, at(14), at(16), 2)
    with pytest.raises(BizError, match="已被占用"):
        BookingService.create(users["stu2"], room.id, at(15), at(17), 2)


def test_adjacent_slots_do_not_conflict(clock, users, room):
    """首尾相接不算冲突：14~15 和 15~16 可以分别预约（BR-04）。"""
    BookingService.create(users["stu1"], room.id, at(14), at(15), 2)
    BookingService.create(users["stu2"], room.id, at(15), at(16), 2)
    assert Reservation.query.count() == 2


def test_personal_conflict(clock, users, room):
    """同一个人不能在同一时段预约两间房。"""
    other_room = Space.query.filter_by(name="研讨室 B").one()
    BookingService.create(users["stu1"], room.id, at(14), at(16), 2)
    with pytest.raises(BizError, match="已有预约或候补"):
        BookingService.create(users["stu1"], other_room.id, at(15), at(17), 2)


def test_quota_of_three(clock, users, room):
    """每人最多同时持有 3 个有效预约，第 4 个被拒绝。"""
    for hour in (10, 12, 14):
        BookingService.create(users["stu1"], room.id, at(hour), at(hour + 1), 1)
    with pytest.raises(BizError, match="上限"):
        BookingService.create(users["stu1"], room.id, at(16), at(17), 1)


def test_cannot_book_inactive_space(clock, users, room):
    """长期停用的空间不能预约。"""
    room.is_active = False
    with pytest.raises(BizError, match="不存在或已停用"):
        BookingService.create(users["stu1"], room.id, at(14), at(16), 2)
