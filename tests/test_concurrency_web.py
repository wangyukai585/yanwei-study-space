"""并发测试与网页端到端测试（对应 AT-01、AT-02、AT-05、AT-07）。"""

import threading

from app.models import Reservation, ResStatus, User, db
from app.services.booking_service import BookingService
from app.services.common import BizError
from tests.conftest import at


def test_concurrent_booking_only_one_wins(app, clock, room):
    """30 个学生同时抢同一间房的同一时段：恰好 1 人成功，其余 29 人得到“已被占用”。

    这是对全局写锁（common.py 中的 transactional）的验证：
    “检查空闲 + 写入预约”必须是一个不可打断的整体。
    """
    # 先造 30 个学生账号。
    for i in range(30):
        user = User(username=f"c{i}", name=f"并发学生{i}", role="student")
        user.set_password("x")
        db.session.add(user)
    db.session.commit()
    user_ids = [u.id for u in User.query.filter(User.username.like("c%")).all()]
    room_id = room.id

    results = []                      # 每个线程把自己的结果放进来
    start_gun = threading.Barrier(30)  # 发令枪：30 个线程都就位后同时起跑

    def worker(user_id):
        # 每个线程需要自己的应用上下文（相当于一个独立的请求）。
        with app.app_context():
            # 先等发令枪再访问数据库：数据库连接池最多 15 个连接，
            # 如果 30 个线程都先占着连接再等待，后一半线程会因拿不到连接而卡住。
            start_gun.wait(timeout=10)
            user = db.session.get(User, user_id)
            try:
                BookingService.create(user, room_id, at(14), at(16), 2)
                results.append("成功")
            except BizError as e:
                results.append(str(e))

    threads = [threading.Thread(target=worker, args=(uid,)) for uid in user_ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count("成功") == 1
    assert sum("已被占用" in r for r in results) == 29
    db.session.expire_all()
    assert Reservation.query.filter_by(space_id=room_id, status=ResStatus.CONFIRMED).count() == 1


# ---------------- 通过网页走完整流程 ----------------

def login(client, username, password):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=True)


def test_login_and_permission(app, clock):
    """登录、错误密码、未登录跳转、学生不能进管理页。"""
    client = app.test_client()
    assert client.get("/me").status_code == 302                       # 未登录 → 跳转登录页
    assert "账号或密码错误" in login(client, "stu1", "wrong").text
    assert "查询空间" in login(client, "stu1", "123456").text

    page = client.get("/admin/spaces", follow_redirects=True)          # 学生访问管理页
    assert "没有权限" in page.text

    client.get("/logout")
    assert client.get("/me").status_code == 302                       # 退出后会话失效


def test_student_flow_through_web(app, clock):
    """学生在网页上：查询 → 预约 → 个人中心看到预约 → 签到 → 签退。"""
    client = app.test_client()
    login(client, "stu1", "123456")
    slot = {"date": "2026-12-14", "start": "14:00", "end": "16:00", "people": "4"}

    page = client.get("/", query_string=slot)
    assert "研讨室 A" in page.text and "可预约" in page.text

    page = client.post("/reserve", data={**slot, "space_id": "1"}, follow_redirects=True)
    assert "预约成功" in page.text and "已确认" in page.text

    clock.set(14, 0)
    page = client.post("/reservations/1/checkin", data={"code": "100001"}, follow_redirects=True)
    assert "签到成功" in page.text and "使用中" in page.text

    page = client.post("/reservations/1/checkout", follow_redirects=True)
    assert "已签退" in page.text


def test_student_sees_only_own_data(app, clock):
    """学生乙的个人中心看不到学生甲的预约，也操作不了它。"""
    a, b = app.test_client(), app.test_client()
    login(a, "stu1", "123456")
    login(b, "stu2", "123456")
    a.post("/reserve", data={"date": "2026-12-14", "start": "14:00", "end": "16:00",
                             "people": "2", "space_id": "1"})

    assert "研讨室 A" not in b.get("/me").text
    page = b.post("/reservations/1/cancel", follow_redirects=True)
    assert "预约不存在" in page.text


def test_admin_flow_through_web(app, clock):
    """管理员在网页上：预览停用影响 → 确认停用 → 日志里能查到。"""
    stu, admin = app.test_client(), app.test_client()
    login(stu, "stu1", "123456")
    stu.post("/reserve", data={"date": "2026-12-14", "start": "14:00", "end": "16:00",
                               "people": "2", "space_id": "1"})
    login(admin, "admin", "admin123")
    form = {"space_id": "1", "date": "2026-12-14", "start": "13:00", "end": "17:00", "reason": "投影仪故障"}

    page = admin.post("/admin/closures/add", data={**form, "step": "preview"})
    assert "确认后将取消以下 1 个预约" in page.text

    page = admin.post("/admin/closures/add", data={**form, "step": "confirm"}, follow_redirects=True)
    assert "共取消 1 个受影响的预约" in page.text
    assert "设置临时停用" in admin.get("/admin/logs").text
    assert "管理员取消" in stu.get("/me").text
