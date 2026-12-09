"""停用服务：管理员设置 / 解除临时停用。对应用例 UC-13。

典型场景：投影仪坏了，管理员把研讨室 A 明天下午设为停用。
"""

from app.clock import Clock
from app.models import Closure, Reservation, ResStatus, Space, WaitlistEntry, WaitStatus, db
from app.services.common import BizError, fmt, notify, transactional, write_log


class ClosureService:

    @staticmethod
    def preview(space_id, start, end):
        """停用影响预览：列出该时段内会被取消的预约，让管理员确认前心里有数。"""
        return Reservation.query.filter(
            Reservation.space_id == space_id,
            Reservation.status.in_(ResStatus.ACTIVE),
            Reservation.start_time < end,
            Reservation.end_time > start,
        ).order_by(Reservation.start_time).all()

    @staticmethod
    @transactional
    def create(admin, space_id, start, end, reason):
        """设置临时停用。返回被取消的预约数量。

        核心要求（FR-16）：停用生效后，这间房在停用时段内不能再有任何占用。
        所以要在同一个事务里做完三件事：
          1. 保存停用记录（此后新预约会被 find_closure 挡住）；
          2. 取消所有相交的有效预约——这是学校的原因，不记学生违约分；
          3. 让所有相交的候补失效。
        系统不会自动把学生换到别的房间，只通知他们重新预约。
        """
        now = Clock.now()
        space = db.session.get(Space, space_id)
        if space is None or space.is_deleted:
            raise BizError("空间不存在")
        if start >= end:
            raise BizError("结束时间必须晚于开始时间")
        if end <= now:
            raise BizError("停用时段已经过去")
        if not reason.strip():
            raise BizError("请填写停用原因")

        db.session.add(Closure(
            space_id=space_id, start_time=start, end_time=end,
            reason=reason.strip(), created_by=admin.name, created_at=now,
        ))

        # 取消相交的预约（这里重新查一遍，而不是用预览时的结果，
        # 因为从预览到确认之间可能又有新预约进来）。
        affected = ClosureService.preview(space_id, start, end)
        for r in affected:
            r.status = ResStatus.ADMIN_CANCELLED
            r.checkout_at = now
            notify(r.user_id,
                   f"因空间临时停用（{reason.strip()}），你的预约 {space.name} "
                   f"{fmt(r.start_time, r.end_time)} 已被取消，不计违约，请重新预约其他空间")

        # 让相交的候补失效。
        entries = WaitlistEntry.query.filter(
            WaitlistEntry.space_id == space_id,
            WaitlistEntry.status.in_(WaitStatus.PENDING),
            WaitlistEntry.start_time < end,
            WaitlistEntry.end_time > start,
        ).all()
        for entry in entries:
            entry.status = WaitStatus.EXPIRED
            notify(entry.user_id,
                   f"因空间临时停用，你的候补 {space.name} "
                   f"{fmt(entry.start_time, entry.end_time)} 已失效")

        write_log(admin.name, "设置临时停用",
                  f"{space.name} {fmt(start, end)}，原因：{reason.strip()}，"
                  f"取消预约 {len(affected)} 个，失效候补 {len(entries)} 个")
        return len(affected)

    @staticmethod
    @transactional
    def remove(admin, closure_id):
        """解除停用。只是让房间重新可以预约，之前被取消的预约不会恢复。"""
        closure = db.session.get(Closure, closure_id)
        if closure is None:
            raise BizError("停用记录不存在")
        write_log(admin.name, "解除临时停用",
                  f"{closure.space.name} {fmt(closure.start_time, closure.end_time)}")
        db.session.delete(closure)
