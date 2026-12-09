"""生成设计文档中的 UML 图（draw.io 格式），并导出为 PNG。

为什么用脚本生成而不是纯手工拖拽？
图里的类名、方法名、消息名必须和代码一致。代码改了之后改这里的数据再运行一次，
图就同步更新，不会出现“图和代码对不上”。生成的 .drawio 文件可以用 draw.io 打开继续手工调整。

用法：python scripts/make_diagrams.py
输出：docs/diagrams/*.drawio 和同名 *.png
"""

import subprocess
from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "diagrams"
DRAWIO = "/Applications/draw.io.app/Contents/MacOS/draw.io"

# 全部图统一配色
BLUE = "fillColor=#E8F1F8;strokeColor=#1D5C8F;"
GREY = "fillColor=#F5F6F8;strokeColor=#6B7684;"
GREEN = "fillColor=#E6F4EC;strokeColor=#1F7A4D;"
ORANGE = "fillColor=#FDF3E1;strokeColor=#A8610B;"
FONT = "fontSize=12;fontColor=#1F2A37;html=1;whiteSpace=wrap;"


class Diagram:
    """一张图：不断往里加“节点”和“连线”，最后保存成 draw.io 的 XML。"""

    def __init__(self, name):
        self.name = name
        self.cells = []
        self.next_id = 2  # 0 和 1 是 draw.io 固定的根节点

    @staticmethod
    def _text(text):
        """转义成 XML 属性值；文字里的换行符换成 draw.io 认识的 <br>。"""
        return escape(text).replace("\n", "&lt;br&gt;")

    def _id(self):
        self.next_id += 1
        return f"c{self.next_id}"

    def node(self, text, x, y, w, h, style):
        """加一个节点（矩形、椭圆、小人等，由 style 决定），返回它的编号。"""
        cid = self._id()
        self.cells.append(
            f'<mxCell id="{cid}" value="{self._text(text)}" style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return cid

    def link(self, src, dst, text="", style=""):
        """在两个节点之间连线。"""
        cid = self._id()
        self.cells.append(
            f'<mxCell id="{cid}" value="{self._text(text)}" style="html=1;fontSize=11;{style}" edge="1" '
            f'parent="1" source="{src}" target="{dst}"><mxGeometry relative="1" as="geometry"/></mxCell>')
        return cid

    def link_label(self, edge, text, position):
        """在连线的某一端加小标签（用于类图的多重性 1、*）。position 取 -1~1，表示靠近起点或终点。"""
        cid = self._id()
        self.cells.append(
            f'<mxCell id="{cid}" value="{self._text(text)}" style="edgeLabel;html=1;fontSize=11;'
            f'labelBackgroundColor=#FFFFFF;" vertex="1" connectable="0" parent="{edge}">'
            f'<mxGeometry x="{position}" relative="1" as="geometry"><mxPoint y="-10" as="offset"/>'
            f'</mxGeometry></mxCell>')

    def line(self, x1, y1, x2, y2, text="", style="", points=()):
        """按坐标画一条线（顺序图里的消息箭头、生命线用它）。"""
        cid = self._id()
        waypoints = "".join(f'<mxPoint x="{px}" y="{py}"/>' for px, py in points)
        waypoints = f'<Array as="points">{waypoints}</Array>' if waypoints else ""
        self.cells.append(
            f'<mxCell id="{cid}" value="{self._text(text)}" style="html=1;fontSize=11;{style}" edge="1" parent="1">'
            f'<mxGeometry relative="1" as="geometry"><mxPoint x="{x1}" y="{y1}" as="sourcePoint"/>'
            f'<mxPoint x="{x2}" y="{y2}" as="targetPoint"/>{waypoints}</mxGeometry></mxCell>')

    def save(self):
        """写出 .drawio 文件，并调用 draw.io 的命令行导出 PNG。"""
        OUT.mkdir(parents=True, exist_ok=True)
        xml = ('<mxfile host="app.diagrams.net"><diagram name="' + self.name + '"><mxGraphModel dx="1000" dy="600" '
               'grid="1" gridSize="10" page="0" math="0" shadow="0"><root><mxCell id="0"/>'
               '<mxCell id="1" parent="0"/>' + "".join(self.cells) + "</root></mxGraphModel></diagram></mxfile>")
        path = OUT / f"{self.name}.drawio"
        path.write_text(xml, encoding="utf-8")
        subprocess.run([DRAWIO, "-x", "-f", "png", "-s", "2", "-b", "12",
                        "-o", str(OUT / f"{self.name}.png"), str(path)],
                       check=True, capture_output=True)
        print("已生成", self.name)


# ======================================================================
# 1. 用例图
# ======================================================================

def use_case_diagram():
    d = Diagram("01-用例图")
    actor = "shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;html=1;fontSize=13;" + BLUE
    oval = "ellipse;" + FONT + BLUE
    d.node("研位 · 校园学习空间预约与候补系统", 200, 20, 640, 800,
           "rounded=0;verticalAlign=top;fontStyle=1;fontSize=14;html=1;fillColor=none;strokeColor=#6B7684;spacingTop=6;")

    student = d.node("学生", -140, 300, 40, 80, actor)
    admin = d.node("管理员", 940, 200, 40, 80, actor)
    timer = d.node("系统时钟\n（时间触发）", 940, 620, 40, 80, actor)

    # (编号+名称, x, y)：左列是学生的用例，右列是管理员和时间触发的用例
    left = ["UC-02 查询空间", "UC-03 创建预约", "UC-04 取消预约", "UC-05 加入候补", "UC-06 退出候补",
            "UC-07 确认候补机会", "UC-08 预约签到", "UC-09 提前签退", "UC-15 查看个人中心"]
    right_admin = ["UC-12 维护空间资料", "UC-13 设置临时停用", "UC-14 撤销违约记录", "UC-16 查看预约总览与日志"]
    right_timer = ["UC-10 处理未签到", "UC-11 自动结束预约", "UC-18 处理候补超时"]

    # 登录是学生和管理员共用的用例，放在左列最上方。
    login = d.node("UC-01 登录系统", 240, 56, 180, 46, oval)
    d.link(student, login, style="endArrow=none;")
    d.link(admin, login, style="endArrow=none;")
    for i, name in enumerate(left):
        uc = d.node(name, 240, 130 + i * 74, 180, 46, oval)
        d.link(student, uc, style="endArrow=none;")
    for i, name in enumerate(right_admin):
        uc = d.node(name, 620, 220 + i * 74, 190, 46, oval)
        d.link(admin, uc, style="endArrow=none;")
    for i, name in enumerate(right_timer):
        uc = d.node(name, 620, 560 + i * 74, 190, 46, "ellipse;" + FONT + ORANGE)
        d.link(timer, uc, style="endArrow=none;")
    d.save()


# ======================================================================
# 2. 类图
# ======================================================================

def class_box(d, name, attrs, methods, x, y, w, color=BLUE, stereotype=""):
    """画一个 UML 类框：类名 / 属性 / 方法 三栏。返回节点编号。"""
    def rows(items):
        return "".join(f'<p style="margin:0 0 0 6px;">{escape(i)}</p>' for i in items)

    head = f'<p style="margin:4px 0 0 0;text-align:center;">'
    if stereotype:
        head += f"<i>«{stereotype}»</i><br>"
    head += f"<b>{name}</b></p>"
    html = head + '<hr size="1" style="border-style:solid;">' + rows(attrs)
    html += '<hr size="1" style="border-style:solid;">' + rows(methods)
    lines = len(attrs) + len(methods) + (2 if stereotype else 1)
    h = 26 + lines * 16
    return d.node(html, x, y, w, h, "verticalAlign=top;align=left;overflow=fill;fontSize=11;html=1;whiteSpace=wrap;" + color)


def entity_class_diagram():
    d = Diagram("02-类图-实体")
    user = class_box(d, "User 用户", [
        "id: int", "username: str", "password_hash: str", "name: str", "role: str",
        "suspended_until: datetime"],
        ["set_password(password)", "check_password(password): bool", "is_suspended(now): bool"], 40, 300, 230)
    res = class_box(d, "Reservation 预约", [
        "id: int", "start_time: datetime", "end_time: datetime", "people: int", "status: ResStatus",
        "created_at: datetime", "checkin_at: datetime", "checkout_at: datetime"],
        ["checkin_open: datetime", "checkin_deadline: datetime"], 400, 300, 230)
    space = class_box(d, "Space 空间", [
        "id: int", "name: str", "campus: str", "building: str", "room_no: str", "capacity: int",
        "has_projector: bool", "allow_discussion: bool", "open_time: str", "close_time: str",
        "rules: str", "checkin_code: str", "is_active: bool", "is_deleted: bool"],
        ["location: str"], 760, 300, 220)
    closure = class_box(d, "Closure 临时停用", [
        "id: int", "start_time: datetime", "end_time: datetime", "reason: str",
        "created_by: str", "created_at: datetime"], [], 1100, 330, 210)
    notification = class_box(d, "Notification 通知", [
        "id: int", "content: str", "created_at: datetime", "is_read: bool"], [], 40, 60, 230)
    penalty = class_box(d, "Penalty 违约记录", [
        "id: int", "reason: str", "points: int", "created_at: datetime",
        "revoked: bool", "revoke_note: str"], [], 400, 60, 230)
    wait = class_box(d, "WaitlistEntry 候补", [
        "id: int", "start_time: datetime", "end_time: datetime", "people: int",
        "status: WaitStatus", "joined_at: datetime", "offer_until: datetime"], [], 400, 640, 230)
    class_box(d, "AuditLog 操作日志", ["id: int", "actor: str", "action: str", "detail: str",
                                   "created_at: datetime"], [], 760, 60, 220, GREY)
    class_box(d, "Setting 系统设置", ["key: str", "value: str"], [], 1100, 60, 210, GREY)
    class_box(d, "ResStatus 预约状态", ["已确认 / 使用中 / 已完成", "已取消 / 管理员取消", "未签到释放"],
              [], 760, 640, 220, GREEN, "enumeration")
    class_box(d, "WaitStatus 候补状态", ["排队中 / 待确认 / 已转正", "已退出 / 已失效"],
              [], 1100, 640, 210, GREEN, "enumeration")

    # 关联：(多的一方, 一的一方)。箭头指向“被引用”的类，两端标多重性。
    assoc = "endArrow=open;endSize=8;"
    for many, one in [(res, user), (res, space), (wait, user), (wait, space),
                      (penalty, user), (penalty, res), (closure, space), (notification, user)]:
        edge = d.link(many, one, style=assoc)
        d.link_label(edge, "*", -0.75)
        d.link_label(edge, "1", 0.75)
    d.save()


def service_class_diagram():
    d = Diagram("03-类图-服务")
    space = class_box(d, "SpaceService 空间服务", [], [
        "search(start, end, people, ...): list", "list_campuses(): list", "save(admin, form, space_id): Space",
        "toggle_active(admin, space_id)", "delete(admin, space_id)"], 40, 60, 260)
    booking = class_box(d, "BookingService 预约服务", [], [
        "create(user, space_id, start, end, people): Reservation", "cancel(user, reservation_id): int",
        "check_in(user, reservation_id, code)", "check_out(user, reservation_id)"], 370, 60, 300)
    task = class_box(d, "TaskService 定时清理服务", [], [
        "run_due_tasks()", "_release_no_shows()", "_finish_ended()"], 740, 60, 220)
    closure = class_box(d, "ClosureService 停用服务", [], [
        "preview(space_id, start, end): list", "create(admin, space_id, start, end, reason): int",
        "remove(admin, closure_id)"], 1030, 60, 280)
    rules = class_box(d, "rules 规则检查", [], [
        "overlaps(a1, a2, b1, b2): bool", "validate_time(start, end, now)",
        "validate_space_fit(space, start, end, people)", "find_closure(space_id, start, end): Closure",
        "room_is_occupied(space_id, start, end): bool", "user_has_conflict(user_id, start, end): bool",
        "quota_is_full(user_id, now): bool"], 40, 330, 260, GREEN, "utility")
    wait = class_box(d, "WaitlistService 候补服务", [], [
        "join(user, space_id, start, end, people): WaitlistEntry", "leave(user, entry_id)",
        "confirm(user, entry_id): Reservation", "allocate(space_id)", "expire_due()"], 370, 330, 300)
    credit = class_box(d, "CreditService 信用服务", [], [
        "current_points(user_id): int", "add_penalty(user, reservation, reason, points)",
        "revoke_penalty(admin, penalty_id, note)"], 740, 330, 250)
    class_box(d, "AuthService 认证服务", [], ["login(username, password): User"], 1030, 220, 280)
    class_box(d, "Clock 系统时钟", [], ["now(): datetime", "advance(minutes)", "reset()"], 1060, 330, 190, GREY)
    class_box(d, "BizError 业务异常", ["message: str"], [], 1060, 450, 190, ORANGE, "exception")
    d.node("说明：服务类不保存状态，方法均为静态方法。\n所有服务通过 Clock.now() 取时间；违反规则时抛出 BizError，由路由层显示给用户。\n服务层读写 models 中的实体类（见实体类图）。",
           40, 520, 630, 60, "shape=note;size=12;align=left;spacingLeft=8;verticalAlign=middle;" + FONT + ORANGE)

    dep = "dashed=1;endArrow=open;endSize=8;"
    for src, dst in [(space, rules), (booking, rules), (booking, wait), (booking, credit),
                     (wait, rules), (credit, wait), (task, credit), (task, wait)]:
        d.link(src, dst, style=dep)
    d.save()


# ======================================================================
# 3. 顺序图
# ======================================================================

def sequence_diagram(name, lifelines, steps, spacing=190):
    """画一张顺序图。

    lifelines: [(标识, 显示名)]，第一个画成小人（参与者）。
    steps: 依次发生的事情，每项是一个元组：
        ("call", 发送方, 接收方, 文字)   实线箭头：调用
        ("ret",  发送方, 接收方, 文字)   虚线箭头：返回
        ("self", 对象, 文字)            自己调用自己
        ("frame", 类型, 条件)           开始一个组合片段（alt 分支 / opt 可选 / loop 循环）
        ("else", 条件)                  alt 的另一个分支
        ("end",)                        组合片段结束
    """
    d = Diagram(name)
    x_of = {key: 80 + i * spacing for i, (key, _) in enumerate(lifelines)}
    row_h, y = 42, 110
    frames, pending = [], []  # frames: 已完成的片段；pending: 还没结束的片段（栈）
    drawn = []                # 先收集消息，最后画，保证消息画在片段框的上层

    for step in steps:
        kind = step[0]
        if kind == "frame":
            pending.append({"kind": step[1], "guard": step[2], "y": y - 14, "dividers": []})
            y += 26
        elif kind == "else":
            pending[-1]["dividers"].append((y - 14, step[1]))
            y += 26
        elif kind == "end":
            frame = pending.pop()
            frame["bottom"] = y - 18
            frames.append(frame)
            y += 12
        else:
            drawn.append((step, y))
            y += row_h + (14 if kind == "self" else 0)
    bottom = y + 10

    # 生命线：顶部的方框（或小人）+ 向下的虚线
    for i, (key, label) in enumerate(lifelines):
        x = x_of[key]
        if i == 0:
            d.node(label, x - 18, 14, 36, 56, "shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;"
                                               "html=1;fontSize=12;" + BLUE)
        else:
            d.node(label, x - 70, 30, 140, 40, "rounded=0;fontStyle=1;" + FONT + BLUE)
        d.line(x, 92 if i == 0 else 70, x, bottom, style="dashed=1;endArrow=none;strokeColor=#6B7684;")

    # 组合片段的框
    left, right = min(x_of.values()) - 60, max(x_of.values()) + 80
    for frame in frames:
        d.node(frame["kind"], left, frame["y"], right - left, frame["bottom"] - frame["y"],
               "shape=umlFrame;width=44;height=20;fontSize=11;html=1;fillColor=#F5F6F8;strokeColor=#6B7684;")
        d.node(f"[{frame['guard']}]", left + 50, frame["y"], 400, 20,
               "text;align=left;verticalAlign=middle;fontSize=11;fontStyle=2;html=1;fontColor=#A8610B;")
        for dy, guard in frame["dividers"]:
            d.line(left, dy, right, dy, style="dashed=1;endArrow=none;strokeColor=#6B7684;")
            d.node(f"[{guard}]", left + 8, dy + 1, 400, 20,
                   "text;align=left;verticalAlign=middle;fontSize=11;fontStyle=2;html=1;fontColor=#A8610B;")

    # 消息箭头
    for step, my in drawn:
        if step[0] == "self":
            x = x_of[step[1]]
            d.line(x, my, x, my + 22, style="endArrow=block;endSize=6;rounded=0;",
                   points=[(x + 36, my), (x + 36, my + 22)])
            d.node(step[2], x + 42, my - 2, 250, 26, "text;align=left;verticalAlign=middle;fontSize=11;html=1;")
        else:
            arrow = "endArrow=block;endSize=6;" if step[0] == "call" else "dashed=1;endArrow=open;endSize=7;"
            d.line(x_of[step[1]], my, x_of[step[2]], my, step[3],
                   style=arrow + "verticalAlign=bottom;labelBackgroundColor=none;")
    d.save()


def sequence_diagrams():
    sequence_diagram("04-顺序图-UC03创建预约", [
        ("u", "学生"), ("r", "student 路由"), ("b", "BookingService"), ("ru", "rules"), ("db", "数据库"),
    ], [
        ("call", "u", "r", "提交预约（空间、时段、人数）"),
        ("call", "r", "b", "create(user, space_id, start, end, people)"),
        ("call", "b", "ru", "validate_slot()  时段与人数合法？"),
        ("call", "b", "ru", "quota_is_full() / user_has_conflict()"),
        ("call", "ru", "db", "查询本人的有效预约与候补"),
        ("call", "b", "ru", "find_closure() / room_is_occupied()"),
        ("call", "ru", "db", "查询该房间相交的停用、预约、占位"),
        ("frame", "alt", "全部检查通过"),
        ("call", "b", "db", "新增 Reservation（已确认）、通知、日志并提交"),
        ("ret", "b", "r", "reservation"),
        ("ret", "r", "u", "跳转个人中心，提示“预约成功”"),
        ("else", "任一检查失败"),
        ("ret", "b", "r", "抛出 BizError（原因），事务回滚"),
        ("ret", "r", "u", "回到查询页，显示失败原因"),
        ("end",),
    ])

    sequence_diagram("05-顺序图-UC04取消预约与候补递补", [
        ("u", "学生"), ("r", "student 路由"), ("b", "BookingService"), ("c", "CreditService"),
        ("w", "WaitlistService"), ("db", "数据库"),
    ], [
        ("call", "u", "r", "点击“取消”"),
        ("call", "r", "b", "cancel(user, reservation_id)"),
        ("call", "b", "db", "读取预约"),
        ("self", "b", "校验：本人、已确认、未开始"),
        ("call", "b", "db", "状态改为“已取消”"),
        ("frame", "opt", "距开始不足 2 小时"),
        ("call", "b", "c", "add_penalty(迟取消, 1 分)"),
        ("call", "c", "db", "新增 Penalty；近 30 天累计 ≥ 4 分则暂停资格"),
        ("end",),
        ("call", "b", "w", "allocate(space_id)  候补递补"),
        ("call", "w", "db", "按入队时间读取“排队中”的候补"),
        ("frame", "loop", "对每条候补"),
        ("self", "w", "资格合格且目标时段完全空闲？（确认期 10 分钟）"),
        ("call", "w", "db", "可满足：改为“待确认”并通知"),
        ("end",),
        ("call", "b", "db", "提交事务（取消、记分、递补一起生效）"),
        ("ret", "b", "r", "本次违约分（0 或 1）"),
        ("ret", "r", "u", "提示取消结果"),
    ], spacing=200)

    sequence_diagram("06-顺序图-UC07确认候补机会", [
        ("u", "学生"), ("r", "student 路由"), ("w", "WaitlistService"), ("ru", "rules"), ("db", "数据库"),
    ], [
        ("call", "u", "r", "点击“确认机会”"),
        ("call", "r", "w", "confirm(user, entry_id)"),
        ("call", "w", "db", "读取候补记录"),
        ("self", "w", "校验：本人、待确认、未过确认截止"),
        ("call", "w", "ru", "quota_is_full() / user_has_conflict(忽略自身)"),
        ("call", "ru", "db", "查询本人的有效预约与候补"),
        ("frame", "alt", "检查通过"),
        ("call", "w", "db", "新增 Reservation（已确认）；候补改为“已转正”并提交"),
        ("ret", "w", "r", "reservation"),
        ("ret", "r", "u", "提示“候补转正成功”"),
        ("else", "机会已过期或资格不满足"),
        ("ret", "w", "r", "抛出 BizError（原因）"),
        ("ret", "r", "u", "显示失败原因"),
        ("end",),
    ])

    sequence_diagram("07-顺序图-UC08预约签到", [
        ("u", "学生"), ("r", "student 路由"), ("b", "BookingService"), ("ck", "Clock"), ("db", "数据库"),
    ], [
        ("call", "u", "r", "输入门口签到码，点击“签到”"),
        ("call", "r", "b", "check_in(user, reservation_id, code)"),
        ("call", "b", "ck", "now()"),
        ("ret", "ck", "b", "系统当前时间"),
        ("call", "b", "db", "读取预约及其空间"),
        ("self", "b", "校验：本人、已确认、签到码与房间一致"),
        ("self", "b", "校验：开始前 10 分钟 ≤ 现在 ≤ 开始后 15 分钟"),
        ("frame", "alt", "校验通过"),
        ("call", "b", "db", "状态改为“使用中”，记录签到时间并提交"),
        ("ret", "r", "u", "提示“签到成功”"),
        ("else", "签到码错误或不在签到窗口"),
        ("ret", "b", "r", "抛出 BizError（原因）"),
        ("ret", "r", "u", "显示失败原因，预约状态不变"),
        ("end",),
    ])

    sequence_diagram("08-顺序图-UC10处理未签到", [
        ("u", "任意用户"), ("a", "请求前置处理"), ("t", "TaskService"), ("c", "CreditService"),
        ("w", "WaitlistService"), ("db", "数据库"),
    ], [
        ("call", "u", "a", "访问任意页面"),
        ("call", "a", "t", "run_due_tasks()"),
        ("call", "t", "db", "查询“已确认”且已过签到截止的预约"),
        ("frame", "loop", "对每条未签到的预约"),
        ("call", "t", "db", "状态改为“未签到释放”，通知本人"),
        ("call", "t", "c", "add_penalty(未签到, 2 分)"),
        ("call", "c", "db", "新增 Penalty；累计 ≥ 4 分则暂停资格 7 天"),
        ("call", "t", "w", "allocate(space_id)  把空出的房间递补给候补"),
        ("end",),
        ("self", "t", "_finish_ended()  到点的“使用中”预约改为“已完成”"),
        ("call", "t", "w", "expire_due()  处理超时未确认的候补并顺延"),
        ("call", "t", "db", "提交事务"),
        ("ret", "a", "u", "继续处理本次请求，页面显示最新状态"),
    ], spacing=200)

    sequence_diagram("09-顺序图-UC13设置临时停用", [
        ("u", "管理员"), ("r", "admin 路由"), ("s", "ClosureService"), ("db", "数据库"),
    ], [
        ("call", "u", "r", "填写空间、时段、原因，点击“预览影响”"),
        ("call", "r", "s", "preview(space_id, start, end)"),
        ("call", "s", "db", "查询相交的有效预约"),
        ("ret", "r", "u", "显示将被取消的预约清单"),
        ("call", "u", "r", "点击“确认停用”"),
        ("call", "r", "s", "create(admin, space_id, start, end, reason)"),
        ("call", "s", "db", "新增 Closure"),
        ("call", "s", "db", "重新查询相交的有效预约与候补"),
        ("frame", "loop", "对每个受影响的预约 / 候补"),
        ("call", "s", "db", "预约改为“管理员取消”（不记违约）；候补改为“已失效”；通知本人"),
        ("end",),
        ("call", "s", "db", "写操作日志并提交事务"),
        ("ret", "s", "r", "被取消的预约数量"),
        ("ret", "r", "u", "提示“停用已生效，共取消 N 个预约”"),
    ], spacing=250)


# ======================================================================
# 4. 状态图
# ======================================================================

def state_diagrams():
    state = "rounded=1;arcSize=40;" + FONT
    start = "ellipse;fillColor=#1F2A37;strokeColor=#1F2A37;"
    arrow = "endArrow=block;endSize=6;labelBackgroundColor=#FFFFFF;"

    d = Diagram("10-状态图-预约")
    s0 = d.node("", -40, 150, 20, 20, start)
    confirmed = d.node("已确认", 160, 140, 110, 40, state + BLUE)
    in_use = d.node("使用中", 500, 140, 110, 40, state + GREEN)
    completed = d.node("已完成", 800, 140, 110, 40, state + GREY)
    cancelled = d.node("已取消", 20, 330, 110, 40, state + GREY)
    no_show = d.node("未签到释放", 400, 330, 110, 40, state + ORANGE)
    admin_cancel = d.node("管理员取消", 500, -30, 110, 40, state + ORANGE)
    d.link(s0, confirmed, "创建预约\n或候补转正", arrow)
    d.link(confirmed, in_use, "签到\n[在签到窗口内且签到码正确]", arrow)
    d.link(in_use, completed, "提前签退\n或到达结束时间", arrow)
    d.link(confirmed, cancelled, "学生取消 [开始之前]\n不足 2 小时记 1 分", arrow)
    d.link(confirmed, no_show, "超过签到截止\n记 2 分", arrow)
    d.link(confirmed, admin_cancel, "临时停用（不记分）", arrow)
    d.link(in_use, admin_cancel, "临时停用", arrow)
    d.save()

    d = Diagram("11-状态图-候补")
    s0 = d.node("", -20, 150, 20, 20, start)
    waiting = d.node("排队中", 120, 140, 110, 40, state + BLUE)
    offered = d.node("待确认\n（占位 10 分钟）", 500, 135, 130, 50, state + ORANGE)
    converted = d.node("已转正", 860, 140, 110, 40, state + GREEN)
    withdrawn = d.node("已退出", 320, -40, 110, 40, state + GREY)
    expired = d.node("已失效", 320, 350, 110, 40, state + GREY)
    d.link(s0, waiting, "加入候补", arrow)
    d.link(waiting, offered, "房间释放且轮到本人\n[距开始 ≥ 10 分钟]", arrow)
    d.link(offered, converted, "确认机会\n[截止时间之前]", arrow)
    d.link(waiting, withdrawn, "主动退出", arrow)
    d.link(offered, withdrawn, "主动退出", arrow)
    d.link(waiting, expired, "时段已开始 / 资格暂停\n/ 空间停用", arrow)
    d.link(offered, expired, "超时未确认 / 空间停用", arrow)
    d.save()


# ======================================================================
# 5. 架构图（分层 + 部署）
# ======================================================================

def architecture_diagram():
    d = Diagram("12-系统架构图")
    layer = "rounded=0;verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;fontStyle=1;fontSize=13;html=1;"
    box = "rounded=1;" + FONT
    arrow = "endArrow=block;endSize=6;labelBackgroundColor=#FFFFFF;"

    browser = d.node("浏览器（学生 / 管理员）\nHTML 页面 + CSS", 330, 10, 300, 50, box + GREY)
    l1 = d.node("路由层 routes：接收请求、取参数、渲染页面", 40, 110, 880, 110, layer + BLUE)
    l2 = d.node("服务层 services：全部业务规则，每个写操作是一个事务", 40, 270, 880, 200, layer + GREEN)
    l3 = d.node("模型层 models：实体类与数据表映射（SQLAlchemy）", 40, 520, 880, 110, layer + ORANGE)
    database = d.node("SQLite 数据库文件\ninstance/yanwei.db", 330, 680, 300, 50,
                      "shape=cylinder3;boundedLbl=1;size=10;" + FONT + GREY)

    for i, text in enumerate(["auth.py\n登录 / 退出 / 权限装饰器", "student.py\n查询、预约、候补、签到、个人中心",
                              "admin.py\n空间、停用、违约、日志、演示时钟", "templates/\nJinja2 页面模板"]):
        d.node(text, 60 + i * 215, 150, 195, 54, box + "fillColor=#FFFFFF;strokeColor=#1D5C8F;")
    names = ["AuthService", "SpaceService", "BookingService", "WaitlistService",
             "CreditService", "ClosureService", "TaskService", "rules（规则检查）"]
    for i, text in enumerate(names):
        d.node(text, 60 + (i % 4) * 215, 310 + (i // 4) * 62, 195, 44, box + "fillColor=#FFFFFF;strokeColor=#1F7A4D;")
    d.node("common：BizError 业务异常、transactional 事务与写锁、通知、日志　　|　　Clock：可调系统时钟",
           60, 436, 840, 24, "text;html=1;fontSize=11;align=left;verticalAlign=middle;")
    for i, text in enumerate(["User", "Space", "Reservation", "WaitlistEntry", "Penalty", "Closure",
                              "Notification", "AuditLog"]):
        d.node(text, 60 + (i % 4) * 215, 556 + (i // 4) * 36, 195, 28, box + "fillColor=#FFFFFF;strokeColor=#A8610B;")

    d.link(browser, l1, "HTTP 请求 / 响应", arrow)
    d.link(l1, l2, "调用服务方法；捕获 BizError 显示提示", arrow)
    d.link(l2, l3, "读写实体对象", arrow)
    d.link(l3, database, "SQL", arrow)
    d.save()


if __name__ == "__main__":
    use_case_diagram()
    entity_class_diagram()
    service_class_diagram()
    sequence_diagrams()
    state_diagrams()
    architecture_diagram()
