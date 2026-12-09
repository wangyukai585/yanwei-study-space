"""取消、签到、签退、未签到处理的测试（对应 AT-08 ~ AT-11）。"""

import pytest

from app.models import Penalty, ResStatus
from app.services.booking_service import BookingService
from app.services.common import BizError
from app.services.credit_service import CreditService
from app.services.task_service import TaskService
from tests.conftest import at, refresh


@pytest.fixture
def booking(clock, users, room):
    """学生甲预约了今天 14:00~16:00 的研讨室 A。"""
    return BookingService.create(users["stu1"], room.id, at(14), at(16), 2)


# ---------------- 取消 ----------------

def test_cancel_exactly_two_hours_before_is_free(clock, users, booking):
    """距开始恰好 2 小时取消：不扣分。"""
    clock.set(12, 0)
    assert BookingService.cancel(users["stu1"], booking.id) == 0
    assert refresh(booking).status == ResStatus.CANCELLED
    assert Penalty.query.count() == 0


def test_cancel_one_second_late_costs_one_point(clock, users, booking):
    """比 2 小时晚 1 秒取消：记 1 分。"""
    clock.set(12, 0, 1)
    assert BookingService.cancel(users["stu1"], booking.id) == 1
    assert CreditService.current_points(users["stu1"].id) == 1


def test_cannot_cancel_after_start(clock, users, booking):
    """到了开始时间就不能取消了。"""
    clock.set(14, 0)
    with pytest.raises(BizError, match="已开始"):
        BookingService.cancel(users["stu1"], booking.id)


def test_cannot_cancel_others_reservation(clock, users, booking):
    """学生乙不能取消学生甲的预约，提示与“不存在”相同（权限隔离，AT-02）。"""
    with pytest.raises(BizError, match="预约不存在"):
        BookingService.cancel(users["stu2"], booking.id)
    assert refresh(booking).status == ResStatus.CONFIRMED


# ---------------- 签到 ----------------

@pytest.mark.parametrize("hour, minute", [(13, 50), (14, 0), (14, 15)])
def test_checkin_inside_window(clock, users, booking, hour, minute):
    """签到窗口 [13:50, 14:15] 的两个端点和中间时刻都能签到。"""
    clock.set(hour, minute)
    BookingService.check_in(users["stu1"], booking.id, "100001")
    assert refresh(booking).status == ResStatus.IN_USE


def test_checkin_too_early(clock, users, booking):
    """比窗口早 1 秒：拒绝。"""
    clock.set(13, 49, 59)
    with pytest.raises(BizError, match="还没到签到时间"):
        BookingService.check_in(users["stu1"], booking.id, "100001")


def test_checkin_too_late(clock, users, booking):
    """比窗口晚 1 秒：拒绝。"""
    clock.set(14, 15, 1)
    with pytest.raises(BizError, match="超过签到截止"):
        BookingService.check_in(users["stu1"], booking.id, "100001")


def test_checkin_wrong_code(clock, users, booking):
    """签到码不是这间房的：拒绝（防止人不在场就签到）。"""
    clock.set(14, 0)
    with pytest.raises(BizError, match="签到码不正确"):
        BookingService.check_in(users["stu1"], booking.id, "999999")


def test_cannot_cancel_after_checkin(clock, users, booking):
    """提前签到之后不能再取消，只能签退。"""
    clock.set(13, 55)
    BookingService.check_in(users["stu1"], booking.id, "100001")
    with pytest.raises(BizError, match="不能取消"):
        BookingService.cancel(users["stu1"], booking.id)


# ---------------- 签退与自动结束 ----------------

def test_checkout_releases_remaining_time(clock, users, room, booking):
    """14:40 提前签退后，别人可以预约 15:00~16:00 的剩余时段。"""
    clock.set(14, 0)
    BookingService.check_in(users["stu1"], booking.id, "100001")
    clock.set(14, 40)
    BookingService.check_out(users["stu1"], booking.id)
    assert refresh(booking).status == ResStatus.COMPLETED
    BookingService.create(users["stu2"], room.id, at(15), at(16), 2)  # 不抛异常即成功


def test_auto_finish_at_end_time(clock, users, booking):
    """没有签退的预约到结束时间自动变为“已完成”。"""
    clock.set(14, 0)
    BookingService.check_in(users["stu1"], booking.id, "100001")
    clock.set(16, 0)
    TaskService.run_due_tasks()
    assert refresh(booking).status == ResStatus.COMPLETED


# ---------------- 未签到 ----------------

def test_no_show_not_released_at_deadline(clock, users, booking):
    """恰好在签到截止时刻（14:15）不释放——此刻签到仍然有效。"""
    clock.set(14, 15)
    TaskService.run_due_tasks()
    assert refresh(booking).status == ResStatus.CONFIRMED


def test_no_show_released_after_deadline(clock, users, room, booking):
    """超过截止时刻后释放、记 2 分；重复执行不会重复扣分；房间重新可订。"""
    clock.set(14, 15, 1)
    TaskService.run_due_tasks()
    TaskService.run_due_tasks()  # 再跑一次，验证可重复执行
    assert refresh(booking).status == ResStatus.NO_SHOW
    assert CreditService.current_points(users["stu1"].id) == 2
    assert Penalty.query.count() == 1
    BookingService.create(users["stu2"], room.id, at(14, 30), at(16), 2)
