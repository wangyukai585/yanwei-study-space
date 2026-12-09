"""预约服务：创建预约、取消预约、签到、签退。

这是系统最核心的一个类，对应用例 UC-03、UC-04、UC-08、UC-09。

预约的状态变化：
    已确认 ──签到──▶ 使用中 ──签退 / 到点──▶ 已完成
      │
      ├──学生取消──▶ 已取消
      ├──临时停用──▶ 管理员取消
      └──超过签到截止──▶ 未签到释放
"""

from datetime import timedelta

from app import config
from app.clock import Clock
from app.models import Reservation, ResStatus, Space, db
from app.services import rules
from app.services.common import BizError, fmt, notify, transactional, write_log
from app.services.credit_service import CreditService
from app.services.waitlist_service import WaitlistService


class BookingService:

    @staticmethod
    @transactional
    def create(user, space_id, start, end, people):
        """创建预约（UC-03）。

        页面上显示“可预约”只是查询那一刻的结果，提交时必须在服务端重新检查一遍：
        因为从“看到”到“点击”之间，房间可能已经被别人订走了。
        检查顺序：空间存在 → 时段合法 → 本人资格 → 房间可用。全部通过才写入。
        """
        now = Clock.now()
        space = db.session.get(Space, space_id)
        if space is None or space.is_deleted or not space.is_active:
            raise BizError("该空间不存在或已停用")

        # 1. 时段、人数本身是否合法
        rules.validate_slot(space, start, end, people, now)

        # 2. 本人资格：是否被暂停、配额是否已满、时间是否和自己别的安排冲突
        if user.is_suspended(now):
            raise BizError(f"预约资格已暂停至 {user.suspended_until:%m-%d %H:%M}")
        if rules.quota_is_full(user.id, now):
            raise BizError(f"有效预约已达 {config.MAX_ACTIVE_RESERVATIONS} 个上限")
        if rules.user_has_conflict(user.id, start, end):
            raise BizError("你在该时段已有预约或候补")

        # 3. 房间是否可用：没被停用、没被别人占
        closure = rules.find_closure(space_id, start, end)
        if closure:
            raise BizError(f"该时段空间临时停用：{closure.reason}")
        if rules.room_is_occupied(space_id, start, end):
            raise BizError("该时段已被占用，可以加入候补")

        # 全部检查通过，预约自动确认（不需要管理员审批，BR-10）。
        reservation = Reservation(
            user_id=user.id, space_id=space_id, start_time=start, end_time=end,
            people=people, status=ResStatus.CONFIRMED, created_at=now,
        )
        db.session.add(reservation)
        notify(user.id, f"预约成功：{space.name} {fmt(start, end)}，请在开始前后按时签到")
        write_log(user.name, "创建预约", f"{space.name} {fmt(start, end)} {people}人")
        return reservation

    @staticmethod
    @transactional
    def cancel(user, reservation_id):
        """学生取消自己的预约（UC-04）。返回本次记的违约分（0 或 1）。

        一次取消要做三件事，放在同一个事务里：
        改预约状态 → 视情况记违约分 → 把空出来的房间递补给候补者。
        """
        now = Clock.now()
        reservation = BookingService._get_own_reservation(user, reservation_id)

        # 只有“已确认”且还没开始的预约能取消；签到后应该走“签退”。
        if reservation.status != ResStatus.CONFIRMED:
            raise BizError(f"该预约{reservation.status}，不能取消")
        if now >= reservation.start_time:
            raise BizError("预约已开始，不能取消")

        reservation.status = ResStatus.CANCELLED
        reservation.checkout_at = now

        # 距开始至少 2 小时取消不扣分；临时放鸽子记 1 分（BR-05）。
        points = 0
        if reservation.start_time - now < timedelta(hours=config.FREE_CANCEL_HOURS):
            points = config.LATE_CANCEL_POINTS
            CreditService.add_penalty(user, reservation, "迟取消", points)

        notify(user.id, f"已取消预约：{reservation.space.name} "
                        f"{fmt(reservation.start_time, reservation.end_time)}")
        write_log(user.name, "取消预约",
                  f"{reservation.space.name} {fmt(reservation.start_time, reservation.end_time)}，记 {points} 分")

        # 房间空出来了，看看有没有候补者可以补上。
        WaitlistService.allocate(reservation.space_id)
        return points

    @staticmethod
    @transactional
    def check_in(user, reservation_id, code):
        """到场签到（UC-08）。

        学生到房间后输入贴在门口的签到码。要同时满足三个条件才算签到成功：
        是本人的“已确认”预约、签到码和这间房对得上、当前时间在签到窗口内。
        """
        now = Clock.now()
        reservation = BookingService._get_own_reservation(user, reservation_id)
        if reservation.status == ResStatus.IN_USE:
            raise BizError("已经签到过了")
        if reservation.status != ResStatus.CONFIRMED:
            raise BizError(f"该预约{reservation.status}，不能签到")

        # 签到码用来证明“人到了这间房”，而不是在别处随手点的。
        if code.strip() != reservation.space.checkin_code:
            raise BizError("签到码不正确，请核对房间门口的签到码")

        # 签到窗口是闭区间：[开始前 10 分钟, 开始后 15 分钟]，两个端点都算有效（BR-06）。
        if now < reservation.checkin_open:
            raise BizError(f"还没到签到时间，{reservation.checkin_open:%H:%M} 起可以签到")
        if now > reservation.checkin_deadline:
            raise BizError("已超过签到截止时间")

        reservation.status = ResStatus.IN_USE
        reservation.checkin_at = now
        write_log(user.name, "签到", f"{reservation.space.name} {fmt(reservation.start_time, reservation.end_time)}")

    @staticmethod
    @transactional
    def check_out(user, reservation_id):
        """提前签退（UC-09）。

        用完提前走的学生主动签退，剩下的时间就能让给别人：
        预约变成“已完成”后不再占用房间，其他人可以预约剩余时段。
        """
        now = Clock.now()
        reservation = BookingService._get_own_reservation(user, reservation_id)
        if reservation.status != ResStatus.IN_USE:
            raise BizError("只有使用中的预约才能签退")

        reservation.status = ResStatus.COMPLETED
        reservation.checkout_at = now
        write_log(user.name, "签退", f"{reservation.space.name} {fmt(reservation.start_time, reservation.end_time)}")
        # 剩余时段空出来了，尝试递补（只会发给时段还没开始的候补）。
        WaitlistService.allocate(reservation.space_id)

    @staticmethod
    def _get_own_reservation(user, reservation_id):
        """按编号取预约，并确认它属于当前用户。

        这是权限控制的关键（FR-02）：即使有人把网址里的编号改成别人的预约号，
        也会在这里被拦下，并且提示和“不存在”一样，不泄露别人预约的存在。
        """
        reservation = db.session.get(Reservation, reservation_id)
        if reservation is None or reservation.user_id != user.id:
            raise BizError("预约不存在")
        return reservation
