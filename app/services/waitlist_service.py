"""候补服务：加入候补、退出候补、确认候补机会、候补递补、候补超时处理。

对应用例 UC-05 ~ UC-07，以及系统自动执行的“候补递补”和“候补超时”。

候补的完整生命周期：
    排队中 ──房间空出、轮到他──▶ 待确认 ──10 分钟内确认──▶ 已转正（生成正式预约）
       │                          │
       └──主动退出──▶ 已退出        └──超时未确认──▶ 已失效（机会顺延给下一位）
"""

from datetime import timedelta

from app import config
from app.clock import Clock
from app.models import Reservation, ResStatus, Space, WaitlistEntry, WaitStatus, db
from app.services import rules
from app.services.common import BizError, fmt, notify, transactional, write_log


class WaitlistService:

    @staticmethod
    @transactional
    def join(user, space_id, start, end, people):
        """学生加入候补（UC-05）。"""
        now = Clock.now()
        space = db.session.get(Space, space_id)
        if space is None or space.is_deleted or not space.is_active:
            raise BizError("该空间不存在或已停用")

        # 先做和预约一样的基本检查：时段、人数是否合法。
        rules.validate_slot(space, start, end, people, now)
        if user.is_suspended(now):
            raise BizError(f"预约资格已暂停至 {user.suspended_until:%m-%d %H:%M}，暂不能候补")

        # 距开始不足 10 分钟就不收候补了：
        # 因为即使马上空出来，也给不了候补者完整的 10 分钟确认期。
        if start - now < timedelta(minutes=config.OFFER_MINUTES):
            raise BizError("距开始不足 10 分钟，不能再加入候补")

        # 候补只针对“被别人占了”的情况。停用的房间不能候补；空着的房间应该直接预约。
        if rules.find_closure(space_id, start, end):
            raise BizError("该时段空间临时停用，不能候补")
        if not rules.room_is_occupied(space_id, start, end):
            raise BizError("该时段目前空闲，请直接预约")

        # 本人该时段已有预约或候补（包括重复候补同一时段）则拒绝。
        if rules.user_has_conflict(user.id, start, end):
            raise BizError("你在该时段已有预约或候补")

        entry = WaitlistEntry(
            user_id=user.id, space_id=space_id, start_time=start, end_time=end,
            people=people, status=WaitStatus.WAITING, joined_at=now,
        )
        db.session.add(entry)
        write_log(user.name, "加入候补", f"{space.name} {fmt(start, end)}")
        return entry

    @staticmethod
    @transactional
    def leave(user, entry_id):
        """学生主动退出候补（UC-06）。"""
        entry = WaitlistService._get_own_entry(user, entry_id)
        if entry.status not in WaitStatus.PENDING:
            raise BizError(f"该候补{entry.status}，无需退出")

        was_offered = entry.status == WaitStatus.OFFERED
        entry.status = WaitStatus.WITHDRAWN
        write_log(user.name, "退出候补", f"{entry.space.name} {fmt(entry.start_time, entry.end_time)}")

        # 如果他手里正握着机会（系统替他占着房间），退出后要把机会让给下一位。
        if was_offered:
            WaitlistService.allocate(entry.space_id)

    @staticmethod
    @transactional
    def confirm(user, entry_id):
        """学生确认候补机会，候补转为正式预约（UC-07）。"""
        now = Clock.now()
        entry = WaitlistService._get_own_entry(user, entry_id)
        if entry.status != WaitStatus.OFFERED:
            raise BizError("该候补当前没有可确认的机会")

        # 必须严格早于截止时间。即使定时清理还没来得及把它标成失效，
        # 这里也会把过期的机会挡住——截止时间以这里的判断为准。
        if now >= entry.offer_until or now >= entry.start_time:
            raise BizError("候补机会已过期")

        # 转正前把资格再查一遍：排队期间他的情况可能已经变了。
        if user.is_suspended(now):
            raise BizError("预约资格已暂停，无法确认")
        if rules.quota_is_full(user.id, now):
            raise BizError(f"有效预约已达 {config.MAX_ACTIVE_RESERVATIONS} 个上限，无法确认")
        # 检查本人冲突时要忽略这条候补自己，否则永远“和自己冲突”。
        if rules.user_has_conflict(user.id, entry.start_time, entry.end_time, ignore_entry_id=entry.id):
            raise BizError("你在该时段已有其他预约或候补")

        # 把“占位”变成“预约”：在同一个事务里新建预约、把候补标为已转正，
        # 中间不存在房间空出来被别人抢走的瞬间。
        reservation = Reservation(
            user_id=user.id, space_id=entry.space_id, start_time=entry.start_time,
            end_time=entry.end_time, people=entry.people,
            status=ResStatus.CONFIRMED, created_at=now,
        )
        db.session.add(reservation)
        entry.status = WaitStatus.CONVERTED
        notify(user.id, f"候补转正成功：{entry.space.name} {fmt(entry.start_time, entry.end_time)}")
        write_log(user.name, "确认候补", f"{entry.space.name} {fmt(entry.start_time, entry.end_time)}")
        return reservation

    # ------------------------------------------------------------------
    # 下面两个方法由系统内部调用（不直接对应页面上的按钮）
    # ------------------------------------------------------------------

    @staticmethod
    def allocate(space_id):
        """候补递补：某间房有时段被释放后，看看排队的人里谁能补上。

        什么时候调用？取消预约、签退、未签到释放、候补退出/超时之后。
        本方法没有 @transactional，因为它总是在别的事务内部被调用，
        和“释放房间”的操作一起提交——释放和递补之间没有空档，
        普通预约无法插队抢走本该给候补者的房间。

        算法：按入队时间从早到晚逐个检查这间房的排队者——
          - 时段已经开始、或本人资格出了问题 → 该候补失效；
          - 距开始不足 10 分钟 → 来不及给确认期，跳过；
          - 想要的时段仍被占用或被停用 → 暂时满足不了，跳过（保留排队位置）；
          - 否则 → 给他 10 分钟确认机会，并替他占住房间。
        一次释放可能同时满足多位候补者（例如 14~16 点空出来，
        甲要 14~15、乙要 15~16，两人都能拿到机会）。
        """
        now = Clock.now()
        queue = WaitlistEntry.query.filter_by(
            space_id=space_id, status=WaitStatus.WAITING,
        ).order_by(WaitlistEntry.joined_at, WaitlistEntry.id).all()

        for entry in queue:
            # 想要的时段已经开始了，候补没有意义了。
            if entry.start_time <= now:
                WaitlistService._expire(entry, "时段已开始")
                continue

            # 资格检查：被暂停、配额满、本人时间冲突的，直接失效，不占着队列。
            if (entry.user.is_suspended(now)
                    or rules.quota_is_full(entry.user_id, now)
                    or rules.user_has_conflict(entry.user_id, entry.start_time, entry.end_time,
                                               ignore_entry_id=entry.id)):
                WaitlistService._expire(entry, "预约资格不满足（暂停、配额已满或时间冲突）")
                continue

            # 来不及给完整的 10 分钟确认期：不发机会，留在队列里等到开始时自然失效。
            if entry.start_time - now < timedelta(minutes=config.OFFER_MINUTES):
                continue

            # 想要的整个时段必须完全空闲才能发机会。
            # 注意：前面循环中刚拿到机会的人也算占用，所以不会给两个人发重叠的机会。
            if rules.find_closure(space_id, entry.start_time, entry.end_time):
                continue
            if rules.room_is_occupied(space_id, entry.start_time, entry.end_time):
                continue

            entry.status = WaitStatus.OFFERED
            entry.offer_until = now + timedelta(minutes=config.OFFER_MINUTES)
            # flush：把这次修改先发给数据库（但不提交），
            # 这样循环到下一个人时，room_is_occupied 能查到这条新占位。
            db.session.flush()
            notify(entry.user_id,
                   f"候补有机会了：{entry.space.name} {fmt(entry.start_time, entry.end_time)}，"
                   f"请在 {entry.offer_until:%H:%M} 前到个人中心确认")
            write_log("系统", "发出候补机会", f"{entry.user.name} {entry.space.name}")

    @staticmethod
    def expire_due():
        """处理到期的候补（由定时清理 TaskService 调用）。

        1. “待确认”但已过确认截止时间 → 失效，并把机会顺延给同一间房的下一位；
        2. “排队中”但想要的时段已经开始 → 失效。
        """
        now = Clock.now()
        timed_out = WaitlistEntry.query.filter(
            WaitlistEntry.status == WaitStatus.OFFERED,
            WaitlistEntry.offer_until <= now,
        ).all()
        for entry in timed_out:
            WaitlistService._expire(entry, "超时未确认")
        # 用 set 去重：同一间房只需要重新递补一次。
        for space_id in {entry.space_id for entry in timed_out}:
            WaitlistService.allocate(space_id)

        started = WaitlistEntry.query.filter(
            WaitlistEntry.status == WaitStatus.WAITING,
            WaitlistEntry.start_time <= now,
        ).all()
        for entry in started:
            WaitlistService._expire(entry, "时段已开始")

    @staticmethod
    def _expire(entry, reason):
        """把一条候补标为失效，并通知本人原因。"""
        entry.status = WaitStatus.EXPIRED
        notify(entry.user_id,
               f"候补已失效（{reason}）：{entry.space.name} {fmt(entry.start_time, entry.end_time)}")

    @staticmethod
    def _get_own_entry(user, entry_id):
        """按编号取候补记录，并确认它属于当前用户（防止改网址操作别人的候补）。"""
        entry = db.session.get(WaitlistEntry, entry_id)
        if entry is None or entry.user_id != user.id:
            raise BizError("候补记录不存在")
        return entry
