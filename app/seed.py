"""演示数据：首次运行时自动写入测试账号和虚构空间。

账号、空间都是为课程演示虚构的，不涉及真实校园账号。
"""

from app.models import Space, User, db

# (账号, 密码, 姓名, 角色)
DEMO_USERS = [
    ("stu1", "123456", "学生甲", "student"),
    ("stu2", "123456", "学生乙", "student"),
    ("stu3", "123456", "学生丙", "student"),
    ("admin", "admin123", "管理员丁", "admin"),
]

# (名称, 校区, 楼宇, 房间号, 容量, 有投影, 可讨论, 签到码, 使用规则)
DEMO_SPACES = [
    ("研讨室 A", "闵行校区", "主图书馆", "B201", 6, True, True, "100001", "可讨论，请控制音量；离开时关闭投影"),
    ("研讨室 B", "闵行校区", "主图书馆", "B202", 8, True, True, "100002", "可讨论，请控制音量；离开时关闭投影"),
    ("静音自习室 1", "闵行校区", "主图书馆", "A305", 4, False, False, "100003", "保持安静，禁止讨论和饮食"),
    ("小组讨论间", "闵行校区", "东上院", "108", 10, True, True, "100004", "可讨论；白板用后请擦净"),
    ("研讨室 C", "徐汇校区", "包玉刚图书馆", "302", 6, False, True, "100005", "可讨论，请控制音量"),
    ("静音自习室 2", "徐汇校区", "包玉刚图书馆", "410", 2, False, False, "100006", "保持安静，禁止讨论和饮食"),
]


def seed_demo_data():
    """数据库里还没有用户时才写入，所以重复启动不会产生重复数据。"""
    if User.query.first() is not None:
        return

    for username, password, name, role in DEMO_USERS:
        user = User(username=username, name=name, role=role)
        user.set_password(password)
        db.session.add(user)

    for name, campus, building, room_no, capacity, projector, discussion, code, rules in DEMO_SPACES:
        db.session.add(Space(
            name=name, campus=campus, building=building, room_no=room_no, capacity=capacity,
            has_projector=projector, allow_discussion=discussion, checkin_code=code, rules=rules,
        ))
    db.session.commit()
