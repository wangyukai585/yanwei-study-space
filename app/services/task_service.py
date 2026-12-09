"""定时清理服务：处理“到时间了该自动发生”的事情。

对应由“时间”触发的三个用例：
  UC-10 处理未签到    UC-11 自动结束预约    UC-18 处理候补超时

实现方式（重要的设计取舍）：
原设计打算开一个后台线程每秒扫描一次。实际实现改成了更简单的“惰性清理”：
每次有人访问页面之前，先调用一次 run_due_tasks() 把到期的事情处理掉。
这样做的理由：
  1. 结果等价——任何人看到页面之前，状态一定已经是最新的；
  2. 不需要多线程，代码少、容易讲清楚，也没有线程同步的风险；
  3. 可重复执行——每一步都只处理“仍处于旧状态”的记录，跑多少次结果都一样。
"""

from datetime import timedelta

from app import config
from app.clock import Clock
from app.models import Reservation, ResStatus
from app.services.common import fmt, notify, transactional, write_log
from app.services.credit_service import CreditService
from app.services.waitlist_service import WaitlistService


class TaskService:

    @staticmethod
    @transactional
    def run_due_tasks():
        """依次执行三项到期处理。在 app/__init__.py 里注册为“每个请求之前执行”。"""
        TaskService._release_no_shows()
        TaskService._finish_ended()
        WaitlistService.expire_due()

    @staticmethod
    def _release_no_shows():
        """未签到处理（UC-10）：过了签到截止时间还是“已确认”的预约，说明人没来。

        处理：状态改为“未签到释放”，记 2 分违约，然后把房间递补给候补者。
        查询条件 start_time < now - 15 分钟 等价于 now > 签到截止时间（严格大于），
        所以恰好在截止那一刻签到仍然有效。
        """
        now = Clock.now()
        deadline_passed = now - timedelta(minutes=config.CHECKIN_AFTER_MINUTES)
        no_shows = Reservation.query.filter(
            Reservation.status == ResStatus.CONFIRMED,
            Reservation.start_time < deadline_passed,
        ).all()
        for r in no_shows:
            r.status = ResStatus.NO_SHOW
            r.checkout_at = now
            notify(r.user_id, f"预约未签到已被释放：{r.space.name} {fmt(r.start_time, r.end_time)}")
            write_log("系统", "未签到释放", f"{r.user.name} {r.space.name} {fmt(r.start_time, r.end_time)}")
            CreditService.add_penalty(r.user, r, "未签到", config.NO_SHOW_POINTS)
            WaitlistService.allocate(r.space_id)

    @staticmethod
    def _finish_ended():
        """自动结束（UC-11）：到了结束时间还在“使用中”的预约，自动改为“已完成”。"""
        now = Clock.now()
        ended = Reservation.query.filter(
            Reservation.status == ResStatus.IN_USE,
            Reservation.end_time <= now,
        ).all()
        for r in ended:
            r.status = ResStatus.COMPLETED
            r.checkout_at = r.end_time
