"""规则检查函数。

预约（BookingService）和候补（WaitlistService）都要做同样的检查：
时段是否合法、房间是否空闲、本人时间是否冲突、配额是否已满。
把这些检查抽成独立函数放在这里，两边共用，避免同一条规则写两遍。

这里的函数只“读”数据、不“改”数据。
"""

from datetime import timedelta

from app import config
from app.models import Closure, Reservation, ResStatus, WaitlistEntry, WaitStatus
from app.services.common import BizError


def overlaps(start_a, end_a, start_b, end_b):
    """判断两个时间段是否重叠。

    时间段是左闭右开区间 [start, end)，所以 14:00~15:00 和 15:00~16:00 不算重叠（BR-04）。
    两段重叠的充要条件：A 的开始早于 B 的结束，并且 B 的开始早于 A 的结束。
    """
    return start_a < end_b and start_b < end_a


def validate_time(start, end, now):
    """检查时段本身是否合法（BR-02），与具体哪间房无关。不合法就抛 BizError。"""
    # 开始和结束都必须落在整点或半点上。
    for t in (start, end):
        if t.minute % config.SLOT_MINUTES != 0 or t.second != 0:
            raise BizError("开始和结束时间必须是整点或半点")

    if start.date() != end.date():
        raise BizError("预约不能跨天")

    minutes = (end - start).total_seconds() / 60
    if minutes < config.MIN_DURATION_MINUTES:
        raise BizError("结束时间必须晚于开始时间，且至少预约 30 分钟")
    if minutes > config.MAX_DURATION_MINUTES:
        raise BizError("单次预约最长 4 小时")

    if start < now:
        raise BizError("开始时间已经过去，请选择之后的时段")
    if start >= now + timedelta(days=config.MAX_ADVANCE_DAYS):
        raise BizError(f"最多只能提前 {config.MAX_ADVANCE_DAYS} 天预约")


def validate_space_fit(space, start, end, people):
    """检查这间房能否满足“人数 + 时段”（BR-01、开放时间）。不满足就抛 BizError。"""
    if people < 1:
        raise BizError("人数必须是正整数")
    if people > space.capacity:
        raise BizError(f"人数超过该空间容量（最多 {space.capacity} 人）")

    # open_time / close_time 是 "08:00" 这样的字符串，
    # 同为 HH:MM 格式的字符串可以直接按字典序比较大小。
    if start.strftime("%H:%M") < space.open_time or end.strftime("%H:%M") > space.close_time:
        raise BizError(f"该空间开放时间为 {space.open_time}~{space.close_time}")


def validate_slot(space, start, end, people, now):
    """预约和候补提交时的完整合法性检查 = 时段合法 + 这间房能满足。

    注意：这里只检查请求本身，不关心房间有没有被别人占。
    """
    validate_time(start, end, now)
    validate_space_fit(space, start, end, people)


def find_closure(space_id, start, end):
    """查这间房在该时段内有没有临时停用。有则返回那条停用记录，没有返回 None。"""
    return Closure.query.filter(
        Closure.space_id == space_id,
        Closure.start_time < end,   # 下面两行就是 overlaps() 的 SQL 写法
        Closure.end_time > start,
    ).first()


def room_is_occupied(space_id, start, end, ignore_entry_id=None):
    """判断这间房在该时段是否已被占用。

    “占用”有两种来源：
    1. 有效预约（已确认 / 使用中）；
    2. 处于“待确认”的候补——系统正替候补者占着房间等他确认，别人不能抢。

    ignore_entry_id：候补者确认自己的机会时，要忽略他自己的那条占位，
    否则会出现“自己挡住自己”的情况。
    """
    reservation = Reservation.query.filter(
        Reservation.space_id == space_id,
        Reservation.status.in_(ResStatus.ACTIVE),
        Reservation.start_time < end,
        Reservation.end_time > start,
    ).first()
    if reservation:
        return True

    query = WaitlistEntry.query.filter(
        WaitlistEntry.space_id == space_id,
        WaitlistEntry.status == WaitStatus.OFFERED,
        WaitlistEntry.start_time < end,
        WaitlistEntry.end_time > start,
    )
    if ignore_entry_id is not None:
        query = query.filter(WaitlistEntry.id != ignore_entry_id)
    return query.first() is not None


def user_has_conflict(user_id, start, end, ignore_entry_id=None):
    """判断学生本人在该时段是否已有别的安排（BR-03：一个人不能同时出现在两间房）。

    本人的有效预约、还没结束的候补，都算“已有安排”。
    """
    reservation = Reservation.query.filter(
        Reservation.user_id == user_id,
        Reservation.status.in_(ResStatus.ACTIVE),
        Reservation.start_time < end,
        Reservation.end_time > start,
    ).first()
    if reservation:
        return True

    query = WaitlistEntry.query.filter(
        WaitlistEntry.user_id == user_id,
        WaitlistEntry.status.in_(WaitStatus.PENDING),
        WaitlistEntry.start_time < end,
        WaitlistEntry.end_time > start,
    )
    if ignore_entry_id is not None:
        query = query.filter(WaitlistEntry.id != ignore_entry_id)
    return query.first() is not None


def quota_is_full(user_id, now):
    """判断学生的预约配额是否已满（BR-03：最多同时持有 3 个未结束的有效预约）。"""
    count = Reservation.query.filter(
        Reservation.user_id == user_id,
        Reservation.status.in_(ResStatus.ACTIVE),
        Reservation.end_time > now,
    ).count()
    return count >= config.MAX_ACTIVE_RESERVATIONS
