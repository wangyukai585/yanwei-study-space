"""信用服务：违约记分、资格暂停、管理员撤销误记。

对应需求 FR-15（违约与暂停）和用例 UC-14（纠正违约记录）。

规则（BR-08）：最近 30 天的违约分累计达到 4 分，暂停预约资格 7 天。
"""

from datetime import timedelta

from app import config
from app.clock import Clock
from app.models import Penalty, WaitlistEntry, WaitStatus, db
from app.services.common import BizError, notify, transactional, write_log
from app.services.waitlist_service import WaitlistService


class CreditService:

    @staticmethod
    def current_points(user_id):
        """计算学生当前的违约分：最近 30 天内、未被撤销的记录分数之和。

        “滚动 30 天”的意思是窗口随时间移动：31 天前的违约会自动不再计入。
        """
        since = Clock.now() - timedelta(days=config.PENALTY_WINDOW_DAYS)
        penalties = Penalty.query.filter(
            Penalty.user_id == user_id,
            Penalty.revoked.is_(False),
            Penalty.created_at > since,
        ).all()
        return sum(p.points for p in penalties)

    @staticmethod
    def add_penalty(user, reservation, reason, points):
        """给学生记一次违约（由取消预约、未签到处理调用，和它们同属一个事务）。

        记分后如果达到阈值，立即暂停资格，并让他还在排队的候补全部失效。
        """
        now = Clock.now()
        db.session.add(Penalty(
            user_id=user.id, reservation_id=reservation.id,
            reason=reason, points=points, created_at=now,
        ))
        # flush 让刚加的这条记录能被下面的 current_points 查询到。
        db.session.flush()
        notify(user.id, f"因{reason}记违约 {points} 分")

        total = CreditService.current_points(user.id)
        # 已经在暂停期内就不重复暂停、也不延长（对应边界规则 C-04）。
        if total >= config.SUSPEND_THRESHOLD and not user.is_suspended(now):
            user.suspended_until = now + timedelta(days=config.SUSPEND_DAYS)
            notify(user.id,
                   f"近 30 天违约分累计 {total} 分，预约资格暂停至 "
                   f"{user.suspended_until:%m-%d %H:%M}（已有预约不受影响）")
            write_log("系统", "暂停资格", f"{user.name} 累计 {total} 分")
            CreditService._invalidate_waitlist(user)

    @staticmethod
    def _invalidate_waitlist(user):
        """资格被暂停后，让该学生所有未结束的候补失效。

        如果其中有“待确认”的（系统正替他占着房间），
        要把房间让出来，重新给那间房的其他候补者递补。
        """
        entries = WaitlistEntry.query.filter(
            WaitlistEntry.user_id == user.id,
            WaitlistEntry.status.in_(WaitStatus.PENDING),
        ).all()
        freed_space_ids = set()
        for entry in entries:
            if entry.status == WaitStatus.OFFERED:
                freed_space_ids.add(entry.space_id)
            entry.status = WaitStatus.EXPIRED
        db.session.flush()
        for space_id in freed_space_ids:
            WaitlistService.allocate(space_id)

    @staticmethod
    @transactional
    def revoke_penalty(admin, penalty_id, note):
        """管理员撤销一条误记的违约（UC-14）。

        例如学生其实到了，但因为网络故障没签上到。
        撤销不是删除：记录保留，只标记“已撤销”并写明依据，之后可以追查是谁、为什么撤销的。
        """
        penalty = db.session.get(Penalty, penalty_id)
        if penalty is None:
            raise BizError("违约记录不存在")
        if penalty.revoked:
            raise BizError("该记录已撤销，无需重复操作")
        if not note.strip():
            raise BizError("请填写撤销依据（如故障说明）")

        penalty.revoked = True
        penalty.revoke_note = note.strip()
        db.session.flush()

        # 撤销后重新算分：如果降到阈值以下，暂停也就没有依据了，立即解除。
        user = penalty.user
        total = CreditService.current_points(user.id)
        if user.is_suspended(Clock.now()) and total < config.SUSPEND_THRESHOLD:
            user.suspended_until = None
            notify(user.id, "违约记录已撤销，预约资格已恢复")

        notify(user.id, f"管理员撤销了你的一条违约记录（{penalty.reason} {penalty.points} 分）")
        write_log(admin.name, "撤销违约", f"{user.name} {penalty.reason}，依据：{penalty.revoke_note}")
