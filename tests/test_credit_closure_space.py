"""违约暂停、临时停用、空间管理与查询的测试（对应 AT-03、AT-04、AT-15、AT-16）。"""

import pytest

from app.models import Closure, Penalty, ResStatus, Space, WaitStatus
from app.services.booking_service import BookingService
from app.services.closure_service import ClosureService
from app.services.common import BizError
from app.services.credit_service import CreditService
from app.services.space_service import SpaceService
from app.services.task_service import TaskService
from app.services.waitlist_service import WaitlistService
from tests.conftest import at, refresh


def make_two_no_shows(clock, user, room):
    """辅助函数：让某学生连续两次未签到（2 分 × 2 = 4 分），触发暂停。返回触发时刻。"""
    BookingService.create(user, room.id, at(10), at(11), 1)
    BookingService.create(user, room.id, at(12), at(13), 1)
    clock.set(10, 16)
    TaskService.run_due_tasks()   # 第一次未签到：2 分
    clock.set(12, 16)
    TaskService.run_due_tasks()   # 第二次未签到：累计 4 分，触发暂停
    return at(12, 16)


# ---------------- 违约与暂停 ----------------

def test_four_points_suspends_for_seven_days(clock, users, room):
    """累计 4 分 → 暂停 7 天；暂停期间不能预约，到期后自动恢复。"""
    stu = users["stu1"]
    triggered_at = make_two_no_shows(clock, stu, room)
    assert CreditService.current_points(stu.id) == 4
    assert refresh(stu).suspended_until == triggered_at.replace(day=triggered_at.day + 7)

    with pytest.raises(BizError, match="资格已暂停"):
        BookingService.create(stu, room.id, at(18), at(19), 1)

    # 7 天后：不需要任何人工操作，资格自动恢复。
    clock.set(12, 16, day_offset=7)
    BookingService.create(stu, room.id, at(14, day_offset=7), at(15, day_offset=7), 1)


def test_three_points_does_not_suspend(clock, users, room):
    """未签到 2 分 + 迟取消 1 分 = 3 分，未达阈值，不暂停。"""
    stu = users["stu1"]
    BookingService.create(stu, room.id, at(10), at(11), 1)
    late = BookingService.create(stu, room.id, at(12), at(13), 1)
    clock.set(10, 16)
    TaskService.run_due_tasks()
    BookingService.cancel(stu, late.id)   # 距 12:00 不足 2 小时
    assert CreditService.current_points(stu.id) == 3
    assert not refresh(stu).is_suspended(clock.current)


def test_suspension_keeps_existing_reservation(clock, users, room):
    """暂停只禁止新预约，已有的预约保留。"""
    stu = users["stu1"]
    kept = BookingService.create(stu, room.id, at(18), at(19), 1)
    make_two_no_shows(clock, stu, room)
    assert refresh(kept).status == ResStatus.CONFIRMED


def test_suspension_invalidates_waitlist(clock, users, room):
    """被暂停后，该学生还在排队的候补全部失效。"""
    stu = users["stu1"]
    BookingService.create(users["stu2"], room.id, at(18), at(20), 1)
    entry = WaitlistService.join(stu, room.id, at(18), at(20), 1)
    make_two_no_shows(clock, stu, room)
    assert refresh(entry).status == WaitStatus.EXPIRED


def test_revoke_penalty_lifts_suspension(clock, users, room):
    """管理员撤销一条误记后分数降到 2 分，暂停随之解除；记录保留并写明依据。"""
    stu, admin = users["stu1"], users["admin"]
    make_two_no_shows(clock, stu, room)
    penalty = Penalty.query.first()

    CreditService.revoke_penalty(admin, penalty.id, "当日图书馆网络故障，工单 #1024")
    assert CreditService.current_points(stu.id) == 2
    assert refresh(stu).suspended_until is None
    assert refresh(penalty).revoked and "工单" in penalty.revoke_note

    with pytest.raises(BizError, match="已撤销"):
        CreditService.revoke_penalty(admin, penalty.id, "重复操作")


def test_old_penalty_falls_out_of_window(clock, users, room):
    """30 天之前的违约不再计入当前分数（滚动窗口）。"""
    stu = users["stu1"]
    BookingService.create(stu, room.id, at(10), at(11), 1)
    clock.set(10, 16)
    TaskService.run_due_tasks()
    assert CreditService.current_points(stu.id) == 2
    clock.set(10, 16, day_offset=30)
    assert CreditService.current_points(stu.id) == 0


# ---------------- 临时停用 ----------------

def test_closure_cancels_without_penalty(clock, users, room):
    """场景 S-03：停用时段内的预约被取消但不扣分，候补失效，之后也订不进来。"""
    admin = users["admin"]
    hit = BookingService.create(users["stu1"], room.id, at(14), at(16), 2)
    safe = BookingService.create(users["stu1"], room.id, at(18), at(19), 2)   # 不在停用时段内
    entry = WaitlistService.join(users["stu2"], room.id, at(14), at(16), 2)

    assert [r.id for r in ClosureService.preview(room.id, at(13), at(17))] == [hit.id]
    assert ClosureService.create(admin, room.id, at(13), at(17), "投影仪故障") == 1

    assert refresh(hit).status == ResStatus.ADMIN_CANCELLED
    assert refresh(safe).status == ResStatus.CONFIRMED
    assert refresh(entry).status == WaitStatus.EXPIRED
    assert Penalty.query.count() == 0   # 学校的原因，不记学生违约

    with pytest.raises(BizError, match="临时停用"):
        BookingService.create(users["stu3"], room.id, at(15), at(16), 2)
    with pytest.raises(BizError, match="不能候补"):
        WaitlistService.join(users["stu3"], room.id, at(15), at(16), 2)


def test_remove_closure_does_not_restore(clock, users, room):
    """解除停用后房间可以重新预约，但之前被取消的预约不会恢复。"""
    admin = users["admin"]
    hit = BookingService.create(users["stu1"], room.id, at(14), at(16), 2)
    ClosureService.create(admin, room.id, at(13), at(17), "维修")
    ClosureService.remove(admin, Closure.query.first().id)
    assert refresh(hit).status == ResStatus.ADMIN_CANCELLED
    BookingService.create(users["stu2"], room.id, at(14), at(16), 2)


def test_closure_requires_reason(clock, users, room):
    with pytest.raises(BizError, match="停用原因"):
        ClosureService.create(users["admin"], room.id, at(13), at(17), "  ")


# ---------------- 查询 ----------------

def test_search_states(clock, users, room):
    """查询结果区分三种状态：可预约、可候补、不可用（停用）。"""
    room_b = Space.query.filter_by(name="研讨室 B").one()
    BookingService.create(users["stu1"], room.id, at(14), at(16), 2)               # A 被占
    ClosureService.create(users["admin"], room_b.id, at(13), at(17), "消杀")        # B 停用

    results = SpaceService.search(at(14), at(16), 4, campus="闵行校区")
    states = {item["space"].name: item["state"] for item in results}
    assert states["研讨室 A"] == "可候补"
    assert states["研讨室 B"] == "不可用"
    assert states["小组讨论间"] == "可预约"


def test_search_filters(clock, users):
    """筛选条件：人数超过容量的、没有投影的房间不出现在结果里。"""
    results = SpaceService.search(at(14), at(16), 8, need_projector=True)
    assert {item["space"].name for item in results} == {"研讨室 B", "小组讨论间"}


def test_search_rejects_past_time(clock, users):
    with pytest.raises(BizError, match="已经过去"):
        SpaceService.search(at(8), at(9), 1)


# ---------------- 空间管理 ----------------

def space_form(space, **changes):
    """生成一份与空间现有资料相同的表单，并覆盖要修改的字段。"""
    form = {
        "name": space.name, "campus": space.campus, "building": space.building,
        "room_no": space.room_no, "capacity": str(space.capacity),
        "open_time": space.open_time, "close_time": space.close_time,
    }
    form.update(changes)
    return form


def test_add_space(clock, users):
    form = {"name": "新研讨室", "campus": "闵行校区", "building": "新图", "room_no": "101",
            "capacity": "5", "open_time": "08:00", "close_time": "22:00", "has_projector": "on"}
    space = SpaceService.save(users["admin"], form)
    assert space.id and space.has_projector and len(space.checkin_code) == 6


def test_capacity_change_blocked_by_existing_reservation(clock, users, room):
    """AT-03：已有 6 人的预约时，容量不能从 6 改成 4；停用处理后才可以改。"""
    admin = users["admin"]
    BookingService.create(users["stu1"], room.id, at(14), at(16), 6)
    with pytest.raises(BizError, match="影响已有预约"):
        SpaceService.save(admin, space_form(room, capacity="4"), room.id)

    ClosureService.create(admin, room.id, at(14), at(16), "调整布局")
    SpaceService.save(admin, space_form(room, capacity="4"), room.id)
    assert refresh(room).capacity == 4


def test_delete_blocked_then_logical(clock, users, room):
    """有未结束预约时不能删除；删除是逻辑删除，历史预约仍能读到房间名。"""
    admin = users["admin"]
    r = BookingService.create(users["stu1"], room.id, at(14), at(16), 2)
    with pytest.raises(BizError, match="不能删除"):
        SpaceService.delete(admin, room.id)

    BookingService.cancel(users["stu1"], r.id)
    SpaceService.delete(admin, room.id)
    assert refresh(room).is_deleted
    assert refresh(r).space.name == "研讨室 A"
