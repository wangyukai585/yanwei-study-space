"""学生端路由：查询空间、预约、候补、签到签退、个人中心。

路由层只做三件事：取参数 → 调服务 → 显示结果。
所有业务规则都在服务层；服务层抛出的 BizError 在这里变成页面上的红色提示。
"""

from datetime import datetime, timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.clock import Clock
from app.models import Notification, Penalty, Reservation, ResStatus, WaitlistEntry, db
from app.routes.auth import login_required
from app.services.booking_service import BookingService
from app.services.common import BizError
from app.services.credit_service import CreditService
from app.services.space_service import SpaceService
from app.services.waitlist_service import WaitlistService

student_bp = Blueprint("student", __name__)


def parse_slot(form):
    """把表单里的 日期 + 开始时间 + 结束时间 拼成两个 datetime 对象。

    页面传来的是字符串，如 date="2026-12-11"、start="14:00"、end="16:00"。
    格式不对就抛 BizError。
    """
    try:
        start = datetime.strptime(f"{form['date']} {form['start']}", "%Y-%m-%d %H:%M")
        end = datetime.strptime(f"{form['date']} {form['end']}", "%Y-%m-%d %H:%M")
        people = int(form.get("people", 1))
    except (KeyError, ValueError):
        raise BizError("请完整填写日期、时间和人数")
    return start, end, people


def time_options():
    """生成下拉框里的时间选项：08:00、08:30 …… 22:00。"""
    return [f"{h:02d}:{m:02d}" for h in range(8, 23) for m in (0, 30) if not (h == 22 and m == 30)]


@student_bp.route("/")
@login_required
def search():
    """查询空间页（UC-02）。查询条件放在网址参数里（GET），方便刷新和返回。"""
    if g.user.is_admin:
        return redirect(url_for("admin.reservations"))

    now = Clock.now()
    args = request.args
    results = None
    # 只有填了日期（即点过“查询”）才真正去查。
    if args.get("date"):
        try:
            start, end, people = parse_slot(args)
            results = SpaceService.search(
                start, end, people,
                campus=args.get("campus", ""),
                need_projector="projector" in args,
                need_discussion="discussion" in args,
            )
        except BizError as e:
            flash(str(e), "error")

    # 表单默认值：今天、下一个整点开始、用 1 小时。
    next_hour = (now + timedelta(hours=1)).replace(minute=0)
    defaults = {
        "date": args.get("date", now.strftime("%Y-%m-%d")),
        "start": args.get("start", f"{min(max(next_hour.hour, 8), 21):02d}:00"),
        "end": args.get("end", f"{min(max(next_hour.hour, 8), 21) + 1:02d}:00"),
        "people": args.get("people", "1"),
    }
    return render_template(
        "search.html", results=results, defaults=defaults, args=args,
        campuses=SpaceService.list_campuses(), time_options=time_options(),
        suspended=g.user.is_suspended(now),
    )


@student_bp.route("/reserve", methods=["POST"])
@login_required
def reserve():
    """提交预约（UC-03）。"""
    try:
        start, end, people = parse_slot(request.form)
        BookingService.create(g.user, int(request.form["space_id"]), start, end, people)
        flash("预约成功！请按时到场签到。", "success")
        return redirect(url_for("student.me"))
    except BizError as e:
        flash(str(e), "error")
        # 失败后回到查询页，并带上原来的查询条件，学生不用重填。
        return redirect(url_for("student.search", **_search_args(request.form)))


@student_bp.route("/waitlist/join", methods=["POST"])
@login_required
def join_waitlist():
    """加入候补（UC-05）。"""
    try:
        start, end, people = parse_slot(request.form)
        WaitlistService.join(g.user, int(request.form["space_id"]), start, end, people)
        flash("已加入候补。房间空出后会通知你，请留意个人中心。", "success")
        return redirect(url_for("student.me"))
    except BizError as e:
        flash(str(e), "error")
        return redirect(url_for("student.search", **_search_args(request.form)))


def _search_args(form):
    """从预约表单中取出查询条件，用于失败后跳回查询页。"""
    return {k: form[k] for k in ("date", "start", "end", "people") if k in form}


@student_bp.route("/me")
@login_required
def me():
    """个人中心（UC-15）：我的预约、候补、违约记录和通知。

    所有查询都带 user_id=g.user.id 条件，所以只能看到自己的数据（NFR-04）。
    """
    now = Clock.now()
    reservations = Reservation.query.filter_by(user_id=g.user.id) \
        .order_by(Reservation.start_time.desc()).all()
    return render_template(
        "me.html",
        # 把预约分成“进行中”和“历史”两组显示。
        active_reservations=[r for r in reservations if r.status in ResStatus.ACTIVE][::-1],
        past_reservations=[r for r in reservations if r.status not in ResStatus.ACTIVE][:10],
        entries=WaitlistEntry.query.filter_by(user_id=g.user.id)
            .order_by(WaitlistEntry.joined_at.desc()).limit(10).all(),
        penalties=Penalty.query.filter_by(user_id=g.user.id)
            .order_by(Penalty.created_at.desc()).all(),
        notifications=Notification.query.filter_by(user_id=g.user.id)
            .order_by(Notification.id.desc()).limit(15).all(),
        points=CreditService.current_points(g.user.id),
        suspended=g.user.is_suspended(now),
    )


def _do(action, success_message):
    """执行一个“点按钮”类的操作，然后回到个人中心。

    取消、签到、签退、退出候补、确认候补的处理流程完全一样：
    调服务 → 成功显示绿色提示 / 失败显示红色提示 → 回个人中心。
    所以抽成一个函数，action 是要执行的那个服务调用。
    """
    try:
        result = action()
        # success_message 可以是固定文字，也可以是根据返回值生成文字的函数。
        flash(success_message(result) if callable(success_message) else success_message, "success")
    except BizError as e:
        flash(str(e), "error")
    return redirect(url_for("student.me"))


@student_bp.route("/reservations/<int:reservation_id>/cancel", methods=["POST"])
@login_required
def cancel(reservation_id):
    """取消预约（UC-04）。"""
    return _do(
        lambda: BookingService.cancel(g.user, reservation_id),
        lambda points: "预约已取消。" + (f"因距开始不足 2 小时，记违约 {points} 分。" if points else "本次不计违约。"),
    )


@student_bp.route("/reservations/<int:reservation_id>/checkin", methods=["POST"])
@login_required
def check_in(reservation_id):
    """签到（UC-08）。"""
    return _do(lambda: BookingService.check_in(g.user, reservation_id, request.form.get("code", "")),
               "签到成功，开始使用。")


@student_bp.route("/reservations/<int:reservation_id>/checkout", methods=["POST"])
@login_required
def check_out(reservation_id):
    """签退（UC-09）。"""
    return _do(lambda: BookingService.check_out(g.user, reservation_id), "已签退，感谢及时释放空间。")


@student_bp.route("/waitlist/<int:entry_id>/leave", methods=["POST"])
@login_required
def leave_waitlist(entry_id):
    """退出候补（UC-06）。"""
    return _do(lambda: WaitlistService.leave(g.user, entry_id), "已退出候补。")


@student_bp.route("/waitlist/<int:entry_id>/confirm", methods=["POST"])
@login_required
def confirm_waitlist(entry_id):
    """确认候补机会（UC-07）。"""
    return _do(lambda: WaitlistService.confirm(g.user, entry_id), "候补转正成功，已生成预约。")


@student_bp.route("/notifications/read", methods=["POST"])
@login_required
def read_notifications():
    """把自己的通知全部标为已读。"""
    Notification.query.filter_by(user_id=g.user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return redirect(url_for("student.me"))
