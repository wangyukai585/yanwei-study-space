"""候补相关测试：加入、递补、确认、超时顺延（对应 AT-12 ~ AT-14）。"""

import pytest

from app.models import Reservation, ResStatus, WaitStatus
from app.services.booking_service import BookingService
from app.services.common import BizError
from app.services.task_service import TaskService
from app.services.waitlist_service import WaitlistService
from tests.conftest import at, refresh


@pytest.fixture
def booking(clock, users, room):
    """学生甲占了今天 14:00~16:00 的研讨室 A。"""
    return BookingService.create(users["stu1"], room.id, at(14), at(16), 2)


def test_join_only_when_occupied(clock, users, room):
    """房间空闲时不能候补，应提示直接预约。"""
    with pytest.raises(BizError, match="请直接预约"):
        WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)


def test_join_ten_minute_boundary(clock, users, room, booking):
    """距开始恰好 10 分钟可以加入，少 1 秒就拒绝。"""
    clock.set(13, 50)
    WaitlistService.join(users["stu2"], room.id, at(14), at(15), 2)
    clock.set(13, 50, 1)
    with pytest.raises(BizError, match="不足 10 分钟"):
        WaitlistService.join(users["stu3"], room.id, at(14), at(15), 2)


def test_duplicate_join_rejected(clock, users, room, booking):
    """同一个人不能重复候补重叠的时段。"""
    WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)
    with pytest.raises(BizError, match="已有预约或候补"):
        WaitlistService.join(users["stu2"], room.id, at(15), at(16), 2)


def test_cancel_gives_offer_and_confirm_converts(clock, users, room, booking):
    """主流程：甲取消 → 乙获得机会 → 乙确认 → 生成乙的预约。"""
    entry = WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)
    clock.set(11, 0)
    BookingService.cancel(users["stu1"], booking.id)

    assert refresh(entry).status == WaitStatus.OFFERED
    assert entry.offer_until == at(11, 10)  # 10 分钟确认期

    reservation = WaitlistService.confirm(users["stu2"], entry.id)
    assert reservation.status == ResStatus.CONFIRMED
    assert reservation.user_id == users["stu2"].id
    assert refresh(entry).status == WaitStatus.CONVERTED


def test_hold_cannot_be_stolen(clock, users, room, booking):
    """候补者“待确认”期间，其他人的普通预约不能抢走这个时段。"""
    WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)
    clock.set(11, 0)
    BookingService.cancel(users["stu1"], booking.id)
    with pytest.raises(BizError, match="已被占用"):
        BookingService.create(users["stu3"], room.id, at(14), at(16), 2)


def test_one_release_serves_two_non_overlapping_entries(clock, users, room, booking):
    """场景 S-02：乙要 14~15、丙要 15~16，甲取消后两人同时获得机会。"""
    e2 = WaitlistService.join(users["stu2"], room.id, at(14), at(15), 2)
    e3 = WaitlistService.join(users["stu3"], room.id, at(15), at(16), 2)
    clock.set(11, 0)
    BookingService.cancel(users["stu1"], booking.id)
    assert refresh(e2).status == WaitStatus.OFFERED
    assert refresh(e3).status == WaitStatus.OFFERED


def test_first_come_first_served(clock, users, room, booking):
    """两人候补同一时段：先排队的乙拿到机会，后排队的丙继续排队。"""
    e2 = WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)
    clock.forward(minutes=1)
    e3 = WaitlistService.join(users["stu3"], room.id, at(14), at(16), 2)
    clock.set(11, 0)
    BookingService.cancel(users["stu1"], booking.id)
    assert refresh(e2).status == WaitStatus.OFFERED
    assert refresh(e3).status == WaitStatus.WAITING


def test_offer_timeout_passes_to_next(clock, users, room, booking):
    """乙超时未确认：机会失效并顺延给丙；乙过期后再点确认会被拒绝。"""
    e2 = WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)
    clock.forward(minutes=1)
    e3 = WaitlistService.join(users["stu3"], room.id, at(14), at(16), 2)
    clock.set(11, 0)
    BookingService.cancel(users["stu1"], booking.id)

    # 恰好到截止时刻（11:10）：即使清理任务还没跑，确认也必须被拒绝。
    clock.set(11, 10)
    with pytest.raises(BizError, match="已过期"):
        WaitlistService.confirm(users["stu2"], e2.id)

    TaskService.run_due_tasks()
    assert refresh(e2).status == WaitStatus.EXPIRED
    assert refresh(e3).status == WaitStatus.OFFERED


def test_confirm_just_before_deadline(clock, users, room, booking):
    """截止前 1 秒确认：成功。"""
    entry = WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)
    clock.set(11, 0)
    BookingService.cancel(users["stu1"], booking.id)
    clock.set(11, 9, 59)
    WaitlistService.confirm(users["stu2"], entry.id)
    assert Reservation.query.filter_by(user_id=users["stu2"].id, status=ResStatus.CONFIRMED).count() == 1


def test_leave_offered_passes_to_next(clock, users, room, booking):
    """乙拿到机会后主动退出：机会立即顺延给丙。"""
    e2 = WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)
    clock.forward(minutes=1)
    e3 = WaitlistService.join(users["stu3"], room.id, at(14), at(16), 2)
    clock.set(11, 0)
    BookingService.cancel(users["stu1"], booking.id)
    WaitlistService.leave(users["stu2"], e2.id)
    assert refresh(e2).status == WaitStatus.WITHDRAWN
    assert refresh(e3).status == WaitStatus.OFFERED


def test_no_offer_within_ten_minutes_of_start(clock, users, room, booking):
    """距开始不足 10 分钟才释放：不再发机会，到开始时刻候补自然失效。"""
    entry = WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)
    clock.set(13, 55)
    BookingService.cancel(users["stu1"], booking.id)
    assert refresh(entry).status == WaitStatus.WAITING
    clock.set(14, 0)
    TaskService.run_due_tasks()
    assert refresh(entry).status == WaitStatus.EXPIRED


def test_cannot_confirm_others_entry(clock, users, room, booking):
    """不能确认别人的候补机会。"""
    entry = WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)
    clock.set(11, 0)
    BookingService.cancel(users["stu1"], booking.id)
    with pytest.raises(BizError, match="候补记录不存在"):
        WaitlistService.confirm(users["stu3"], entry.id)
