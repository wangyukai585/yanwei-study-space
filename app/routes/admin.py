"""管理端路由：预约总览、空间管理、临时停用、违约处理、操作日志、演示时钟。

所有路由都加了 @admin_required，学生访问会被拦截。
"""

from datetime import datetime

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.clock import Clock
from app.models import AuditLog, Closure, Penalty, Reservation, Space, WaitlistEntry, db
from app.routes.auth import admin_required
from app.routes.student import time_options
from app.services.closure_service import ClosureService
from app.services.common import BizError
from app.services.credit_service import CreditService
from app.services.space_service import SpaceService

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _run(action, success_message, back):
    """执行一个管理操作，成功或失败都给出提示，然后跳回 back 指定的页面。"""
    try:
        action()
        flash(success_message, "success")
    except BizError as e:
        flash(str(e), "error")
    return redirect(url_for(back))


# ---------------- 预约总览（UC-16） ----------------

@admin_bp.route("/reservations")
@admin_required
def reservations():
    """按日期查看全部预约和候补，默认显示今天。"""
    day_text = request.args.get("date") or Clock.now().strftime("%Y-%m-%d")
    try:
        day_start = datetime.strptime(day_text, "%Y-%m-%d")
    except ValueError:
        day_start = Clock.now().replace(hour=0, minute=0, second=0)
        day_text = day_start.strftime("%Y-%m-%d")
    day_end = day_start.replace(hour=23, minute=59, second=59)

    return render_template(
        "admin/reservations.html", date=day_text,
        reservations=Reservation.query.filter(Reservation.start_time.between(day_start, day_end))
            .order_by(Reservation.start_time).all(),
        entries=WaitlistEntry.query.filter(WaitlistEntry.start_time.between(day_start, day_end))
            .order_by(WaitlistEntry.joined_at).all(),
    )


# ---------------- 空间管理（UC-12） ----------------

@admin_bp.route("/spaces")
@admin_required
def spaces():
    """空间列表。网址带 ?edit=编号 时，表单里填入该空间的现有资料供修改。"""
    editing = None
    if request.args.get("edit"):
        editing = db.session.get(Space, int(request.args["edit"]))
    return render_template(
        "admin/spaces.html", editing=editing, time_options=time_options(),
        spaces=Space.query.filter_by(is_deleted=False).order_by(Space.campus, Space.building, Space.room_no).all(),
    )


@admin_bp.route("/spaces/save", methods=["POST"])
@admin_required
def save_space():
    """保存空间：表单里有 space_id 是修改，没有是新增。"""
    space_id = request.form.get("space_id")
    return _run(lambda: SpaceService.save(g.user, request.form, int(space_id) if space_id else None),
                "空间资料已保存。", "admin.spaces")


@admin_bp.route("/spaces/<int:space_id>/toggle", methods=["POST"])
@admin_required
def toggle_space(space_id):
    return _run(lambda: SpaceService.toggle_active(g.user, space_id), "空间状态已更新。", "admin.spaces")


@admin_bp.route("/spaces/<int:space_id>/delete", methods=["POST"])
@admin_required
def delete_space(space_id):
    return _run(lambda: SpaceService.delete(g.user, space_id), "空间已删除。", "admin.spaces")


# ---------------- 临时停用（UC-13） ----------------

@admin_bp.route("/closures")
@admin_required
def closures():
    """停用管理页：上方是设置表单，下方是已有停用列表。"""
    return render_template(
        "admin/closures.html", time_options=time_options(), preview=None, form={},
        spaces=Space.query.filter_by(is_deleted=False).order_by(Space.name).all(),
        closures=Closure.query.order_by(Closure.start_time.desc()).all(),
    )


@admin_bp.route("/closures/add", methods=["POST"])
@admin_required
def add_closure():
    """设置停用分两步：先“预览影响”，看到会取消哪些预约后，再“确认停用”。

    两步用同一个表单，靠提交按钮的 name=step 区分。
    """
    form = request.form
    try:
        start = datetime.strptime(f"{form['date']} {form['start']}", "%Y-%m-%d %H:%M")
        end = datetime.strptime(f"{form['date']} {form['end']}", "%Y-%m-%d %H:%M")
        space_id = int(form["space_id"])
    except (KeyError, ValueError):
        flash("请完整填写空间、日期和时间", "error")
        return redirect(url_for("admin.closures"))

    if form.get("step") == "preview":
        # 预览：只查不改，把受影响的预约列出来，表单内容原样带回。
        return render_template(
            "admin/closures.html", time_options=time_options(), form=form,
            preview=ClosureService.preview(space_id, start, end),
            spaces=Space.query.filter_by(is_deleted=False).order_by(Space.name).all(),
            closures=Closure.query.order_by(Closure.start_time.desc()).all(),
        )

    try:
        count = ClosureService.create(g.user, space_id, start, end, form.get("reason", ""))
        flash(f"停用已生效，共取消 {count} 个受影响的预约，并已通知相关学生。", "success")
    except BizError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.closures"))


@admin_bp.route("/closures/<int:closure_id>/delete", methods=["POST"])
@admin_required
def delete_closure(closure_id):
    return _run(lambda: ClosureService.remove(g.user, closure_id),
                "已解除停用（之前被取消的预约不会恢复）。", "admin.closures")


# ---------------- 违约处理（UC-14） ----------------

@admin_bp.route("/penalties")
@admin_required
def penalties():
    return render_template("admin/penalties.html",
                           penalties=Penalty.query.order_by(Penalty.created_at.desc()).all())


@admin_bp.route("/penalties/<int:penalty_id>/revoke", methods=["POST"])
@admin_required
def revoke_penalty(penalty_id):
    return _run(lambda: CreditService.revoke_penalty(g.user, penalty_id, request.form.get("note", "")),
                "违约记录已撤销，学生的分数和资格已重新计算。", "admin.penalties")


# ---------------- 操作日志（FR-18） ----------------

@admin_bp.route("/logs")
@admin_required
def logs():
    """日志只能看，没有提供任何修改或删除的入口。"""
    return render_template("admin/logs.html",
                           logs=AuditLog.query.order_by(AuditLog.id.desc()).limit(100).all())


# ---------------- 演示时钟 ----------------

@admin_bp.route("/clock", methods=["POST"])
@admin_required
def clock():
    """调整演示时钟：拨快若干分钟，或恢复真实时间。

    用于现场演示“未签到”“候补超时”这类需要等时间的功能（详见 clock.py）。
    """
    if request.form.get("action") == "reset":
        Clock.reset()
        flash("已恢复为真实时间。", "success")
    else:
        try:
            minutes = int(request.form.get("minutes", ""))
            if minutes <= 0:
                raise ValueError
        except ValueError:
            flash("请输入正整数分钟数", "error")
            return redirect(request.referrer or url_for("admin.reservations"))
        Clock.advance(minutes)
        flash(f"系统时间已拨快 {minutes} 分钟。", "success")
    # request.referrer 是“从哪个页面来的”，调完时钟回到原页面。
    return redirect(request.referrer or url_for("admin.reservations"))
