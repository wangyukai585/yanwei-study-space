"""演示时钟与管理端页面的测试。"""

from datetime import datetime, timedelta

from app.clock import Clock
from app.models import Penalty, Space
from app.services.booking_service import BookingService
from app.services.task_service import TaskService
from tests.conftest import at
from tests.test_concurrency_web import login


def test_clock_advance_and_reset(app):
    """演示时钟：拨快后系统时间 = 真实时间 + 偏移；恢复后偏移归零。（本测试用真实时钟）"""
    assert Clock.offset_minutes() == 0
    Clock.advance(30)
    Clock.advance(15)
    assert Clock.offset_minutes() == 45
    # 系统时间应比真实时间快 45 分钟（允许 2 秒误差）。
    diff = Clock.now() - datetime.now()
    assert abs(diff - timedelta(minutes=45)) < timedelta(seconds=2)
    Clock.reset()
    assert Clock.offset_minutes() == 0


def test_admin_clock_through_web(app):
    """管理员在页面上拨快时钟；输入非法分钟数会被拒绝。"""
    admin = app.test_client()
    login(admin, "admin", "admin123")
    page = admin.post("/admin/clock", data={"minutes": "20", "action": "advance"}, follow_redirects=True)
    assert "已拨快 20 分钟" in page.text
    page = admin.post("/admin/clock", data={"minutes": "-5", "action": "advance"}, follow_redirects=True)
    assert "请输入正整数" in page.text
    page = admin.post("/admin/clock", data={"action": "reset"}, follow_redirects=True)
    assert "已恢复为真实时间" in page.text


def test_admin_space_and_penalty_pages(app, clock, users, room):
    """管理员在页面上：新增空间、停用空间、撤销违约，各页面都能正常显示结果。"""
    # 先造一条未签到违约。
    BookingService.create(users["stu1"], room.id, at(10), at(11), 1)
    clock.set(10, 16)
    TaskService.run_due_tasks()

    admin = app.test_client()
    login(admin, "admin", "admin123")

    page = admin.post("/admin/spaces/save", follow_redirects=True, data={
        "name": "新研讨室", "campus": "闵行校区", "building": "新图书馆", "room_no": "101",
        "capacity": "5", "open_time": "08:00", "close_time": "22:00", "allow_discussion": "on"})
    assert "空间资料已保存" in page.text and "新研讨室" in page.text

    new_id = Space.query.filter_by(name="新研讨室").one().id
    page = admin.post(f"/admin/spaces/{new_id}/toggle", follow_redirects=True)
    assert "长期停用" in page.text

    assert "未签到" in admin.get("/admin/penalties").text
    penalty_id = Penalty.query.one().id
    page = admin.post(f"/admin/penalties/{penalty_id}/revoke", data={"note": "网络故障"}, follow_redirects=True)
    assert "违约记录已撤销" in page.text and "已撤销" in page.text

    assert "未签到释放" in admin.get("/admin/reservations?date=2026-12-14").text
