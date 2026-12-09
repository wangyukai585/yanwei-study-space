"""登录、退出，以及两个权限检查装饰器。"""

from functools import wraps

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from app.services.auth_service import AuthService
from app.services.common import BizError

auth_bp = Blueprint("auth", __name__)


def login_required(view):
    """装饰器：必须登录才能访问。没登录就跳转到登录页。

    用法：在路由函数上面写 @login_required。
    """

    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapper


def admin_required(view):
    """装饰器：必须是管理员才能访问。

    权限在服务端检查（FR-02）：学生即使手动输入管理页面的网址，也会被这里拦住。
    """

    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login"))
        if not g.user.is_admin:
            flash("没有权限访问管理页面", "error")
            return redirect(url_for("student.search"))
        return view(*args, **kwargs)

    return wrapper


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """登录页。GET 请求显示表单，POST 请求处理提交。"""
    if request.method == "POST":
        try:
            user = AuthService.login(request.form.get("username", ""), request.form.get("password", ""))
        except BizError as e:
            flash(str(e), "error")  # flash 把提示存起来，下一个页面显示一次
            return render_template("login.html")

        # 登录成功：把用户编号存进会话。会话保存在浏览器 Cookie 里并带有签名，无法伪造。
        session.clear()
        session["user_id"] = user.id
        # 管理员进管理端首页，学生进查询页。
        return redirect(url_for("admin.reservations") if user.is_admin else url_for("student.search"))
    return render_template("login.html")


@auth_bp.route("/logout")
def logout():
    """退出登录：清空会话。"""
    session.clear()
    return redirect(url_for("auth.login"))
