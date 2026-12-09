"""数据模型（实体类）。

每个类对应数据库里的一张表，类的属性对应表的列。
这里用的是 SQLAlchemy 这个 ORM 库：我们操作 Python 对象，它负责翻译成 SQL。
例如 Reservation.query.filter_by(user_id=1).all() 相当于
    SELECT * FROM reservation WHERE user_id = 1

本文件共 8 个实体类 + 2 个状态常量类，对应《软件设计模型》中的类图。
"""

from datetime import timedelta

from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

from app import config

# db 是整个程序共用的数据库对象，在 app/__init__.py 里与 Flask 应用绑定。
db = SQLAlchemy()


class ResStatus:
    """预约的状态。状态直接存中文，页面显示和数据库里看到的完全一致。"""

    CONFIRMED = "已确认"         # 预约成功，还没签到
    IN_USE = "使用中"            # 已签到，正在使用
    COMPLETED = "已完成"         # 正常结束（签退或到点自动结束）
    CANCELLED = "已取消"         # 学生自己取消
    ADMIN_CANCELLED = "管理员取消"  # 因临时停用被管理员取消，不扣分
    NO_SHOW = "未签到释放"        # 超过签到截止时间仍没来，房间被释放

    # “有效预约”= 正在占着房间的预约。判断房间是否空闲时只看这两种状态。
    ACTIVE = (CONFIRMED, IN_USE)


class WaitStatus:
    """候补的状态。"""

    WAITING = "排队中"     # 在队列里等房间空出来
    OFFERED = "待确认"     # 房间空出来了，系统给了 10 分钟确认机会（期间替他占着房间）
    CONVERTED = "已转正"   # 学生确认了机会，候补变成了正式预约
    WITHDRAWN = "已退出"   # 学生主动退出
    EXPIRED = "已失效"     # 超时未确认、时段已开始、被停用或资格被暂停

    # 还“活着”的候补：既没转正也没结束。
    PENDING = (WAITING, OFFERED)


class User(db.Model):
    """用户：学生或管理员。"""

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(32), unique=True, nullable=False)  # 登录账号
    password_hash = db.Column(db.String(256), nullable=False)         # 只存密码的哈希值，不存明文
    name = db.Column(db.String(32), nullable=False)                   # 显示用的姓名
    role = db.Column(db.String(16), nullable=False, default="student")  # student 或 admin
    # 预约资格暂停到什么时候；为空表示没有被暂停。
    suspended_until = db.Column(db.DateTime)

    def set_password(self, password):
        """把明文密码加盐哈希后保存。数据库泄露也看不到原密码。"""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        """登录时校验密码：把输入的密码用同样方式哈希后比对。"""
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role == "admin"

    def is_suspended(self, now):
        """当前是否处于暂停期。

        暂停是“实时判断”的：只要当前时间过了 suspended_until 就自动恢复，
        不需要定时任务去改数据库（对应用例“恢复预约资格”）。
        """
        return self.suspended_until is not None and now < self.suspended_until


class Space(db.Model):
    """学习空间：一间可以整体预约的自习室或研讨室。"""

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), nullable=False)       # 名称，如“研讨室 A”
    campus = db.Column(db.String(32), nullable=False)     # 校区
    building = db.Column(db.String(64), nullable=False)   # 楼宇
    room_no = db.Column(db.String(32), nullable=False)    # 房间号
    capacity = db.Column(db.Integer, nullable=False)      # 最多容纳人数
    has_projector = db.Column(db.Boolean, default=False)  # 是否有投影
    allow_discussion = db.Column(db.Boolean, default=False)  # 是否允许讨论（研讨室允许，静音自习室不允许）
    open_time = db.Column(db.String(5), default="08:00")  # 每天开放时间，格式 HH:MM
    close_time = db.Column(db.String(5), default="22:00")  # 每天关闭时间
    rules = db.Column(db.String(200), default="")         # 使用规则说明
    # 签到码：贴在房间门口（相当于需求里的“固定二维码”），学生到场后输入它来证明自己到了这间房。
    checkin_code = db.Column(db.String(16), nullable=False)
    is_active = db.Column(db.Boolean, default=True)       # False 表示长期停用，学生查不到
    # 逻辑删除：只打标记不真删，这样历史预约仍能显示房间名。
    is_deleted = db.Column(db.Boolean, default=False)

    @property
    def location(self):
        """拼出完整位置，页面上直接显示。"""
        return f"{self.campus} {self.building} {self.room_no}"


class Reservation(db.Model):
    """预约：某位学生在某个时段独占某间空间。"""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    space_id = db.Column(db.Integer, db.ForeignKey("space.id"), nullable=False)
    start_time = db.Column(db.DateTime, nullable=False)   # 开始时间（含）
    end_time = db.Column(db.DateTime, nullable=False)     # 结束时间（不含），即区间 [start, end)
    people = db.Column(db.Integer, nullable=False)        # 使用人数
    status = db.Column(db.String(16), nullable=False, default=ResStatus.CONFIRMED)
    created_at = db.Column(db.DateTime, nullable=False)   # 下单时间
    checkin_at = db.Column(db.DateTime)                   # 实际签到时间
    checkout_at = db.Column(db.DateTime)                  # 实际结束时间

    # relationship 让我们可以直接写 reservation.user.name、reservation.space.name，
    # SQLAlchemy 会自动根据外键去查对应的行。
    user = db.relationship("User")
    space = db.relationship("Space")

    @property
    def checkin_open(self):
        """签到窗口的起点：开始前 10 分钟。"""
        return self.start_time - timedelta(minutes=config.CHECKIN_BEFORE_MINUTES)

    @property
    def checkin_deadline(self):
        """签到窗口的终点：开始后 15 分钟。超过它还没签到就算未签到。"""
        return self.start_time + timedelta(minutes=config.CHECKIN_AFTER_MINUTES)


class WaitlistEntry(db.Model):
    """候补记录：想要的房间时段被别人占了，先排队等。"""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    space_id = db.Column(db.Integer, db.ForeignKey("space.id"), nullable=False)
    start_time = db.Column(db.DateTime, nullable=False)   # 想要的时段
    end_time = db.Column(db.DateTime, nullable=False)
    people = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(16), nullable=False, default=WaitStatus.WAITING)
    joined_at = db.Column(db.DateTime, nullable=False)    # 入队时间，决定先来后到
    # 只有“待确认”状态才有值：必须在这个时间之前确认，否则机会作废。
    offer_until = db.Column(db.DateTime)

    user = db.relationship("User")
    space = db.relationship("Space")


class Penalty(db.Model):
    """违约记录：迟取消记 1 分，未签到记 2 分。"""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    reservation_id = db.Column(db.Integer, db.ForeignKey("reservation.id"), nullable=False)
    reason = db.Column(db.String(32), nullable=False)     # “迟取消”或“未签到”
    points = db.Column(db.Integer, nullable=False)        # 记几分
    created_at = db.Column(db.DateTime, nullable=False)   # 违约发生时间，用于 30 天滚动统计
    # 管理员撤销误记时不删除记录，只打标记并写明原因，保证可追溯。
    revoked = db.Column(db.Boolean, default=False)
    revoke_note = db.Column(db.String(200), default="")

    user = db.relationship("User")
    reservation = db.relationship("Reservation")


class Closure(db.Model):
    """临时停用：管理员因维修等原因，让某间空间在一段时间内不可预约。"""

    id = db.Column(db.Integer, primary_key=True)
    space_id = db.Column(db.Integer, db.ForeignKey("space.id"), nullable=False)
    start_time = db.Column(db.DateTime, nullable=False)
    end_time = db.Column(db.DateTime, nullable=False)
    reason = db.Column(db.String(200), nullable=False)    # 停用原因，会显示给学生
    created_by = db.Column(db.String(32), nullable=False)  # 操作的管理员姓名
    created_at = db.Column(db.DateTime, nullable=False)

    space = db.relationship("Space")


class Notification(db.Model):
    """站内通知：预约成功、被取消、候补有机会等事件都会给学生发一条。"""

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    content = db.Column(db.String(300), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False)
    is_read = db.Column(db.Boolean, default=False)


class AuditLog(db.Model):
    """操作日志：关键操作都记一笔，只增不改，出了问题可以追查。"""

    id = db.Column(db.Integer, primary_key=True)
    actor = db.Column(db.String(32), nullable=False)      # 谁做的（姓名，或“系统”）
    action = db.Column(db.String(32), nullable=False)     # 做了什么，如“创建预约”
    detail = db.Column(db.String(300), default="")        # 具体内容
    created_at = db.Column(db.DateTime, nullable=False)


class Setting(db.Model):
    """系统设置（键值对）。目前只用来保存“演示时钟”的偏移量。"""

    key = db.Column(db.String(32), primary_key=True)
    value = db.Column(db.String(64), nullable=False)
