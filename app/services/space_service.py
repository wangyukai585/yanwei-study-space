"""空间服务：学生查询空间、管理员维护空间资料。

对应用例 UC-02（查询空间）和 UC-12（维护空间资料）。
"""

import secrets
from datetime import timedelta

from app import config
from app.clock import Clock
from app.models import Reservation, ResStatus, Space, db
from app.services import rules
from app.services.common import BizError, transactional, write_log

# 查询结果里每间房的三种状态
STATE_FREE = "可预约"
STATE_WAITLIST = "可候补"
STATE_UNAVAILABLE = "不可用"


class SpaceService:

    @staticmethod
    def search(start, end, people, campus="", need_projector=False, need_discussion=False):
        """按条件查询空间（UC-02）。

        返回一个列表，每个元素是字典：{"space": 空间对象, "state": 状态, "reason": 说明}。
        查询只是“看一眼”，不会锁定房间；真正预约时 BookingService 还会再检查一次。
        """
        now = Clock.now()
        # 时段本身不合法（比如选了过去的时间）直接报错，不用再查房间。
        rules.validate_time(start, end, now)
        if people < 1:
            raise BizError("人数必须是正整数")

        # 第一步：用 SQL 筛出“硬件条件”符合的房间。
        query = Space.query.filter(
            Space.is_deleted.is_(False),
            Space.is_active.is_(True),
            Space.capacity >= people,
        )
        if campus:
            query = query.filter(Space.campus == campus)
        if need_projector:
            query = query.filter(Space.has_projector.is_(True))
        if need_discussion:
            query = query.filter(Space.allow_discussion.is_(True))

        # 第二步：逐间判断该时段的可用状态。
        results = []
        for space in query.order_by(Space.campus, Space.building, Space.room_no).all():
            try:
                rules.validate_space_fit(space, start, end, people)
            except BizError:
                continue  # 该时段不在这间房的开放时间内，不显示

            closure = rules.find_closure(space.id, start, end)
            if closure:
                # 停用的房间既不能预约也不能候补，但要告诉学生原因。
                state, reason = STATE_UNAVAILABLE, f"临时停用：{closure.reason}"
            elif not rules.room_is_occupied(space.id, start, end):
                state, reason = STATE_FREE, ""
            elif start - now >= timedelta(minutes=config.OFFER_MINUTES):
                state, reason = STATE_WAITLIST, "该时段已被占用"
            else:
                state, reason = STATE_UNAVAILABLE, "已被占用，且距开始不足 10 分钟，不能候补"
            results.append({"space": space, "state": state, "reason": reason})
        return results

    @staticmethod
    def list_campuses():
        """列出所有校区名，供查询页面的下拉框使用。"""
        rows = db.session.query(Space.campus).filter(Space.is_deleted.is_(False)).distinct().all()
        return sorted(row[0] for row in rows)

    # ------------------------------------------------------------------
    # 以下是管理员操作
    # ------------------------------------------------------------------

    @staticmethod
    @transactional
    def save(admin, form, space_id=None):
        """新增或修改空间（UC-12）。space_id 为空表示新增，否则是修改。

        form 是页面表单提交上来的字典。
        """
        name = form.get("name", "").strip()
        campus = form.get("campus", "").strip()
        building = form.get("building", "").strip()
        room_no = form.get("room_no", "").strip()
        if not (name and campus and building and room_no):
            raise BizError("名称、校区、楼宇、房间号都必须填写")
        try:
            capacity = int(form.get("capacity", ""))
        except ValueError:
            raise BizError("容量必须是整数")
        if capacity < 1:
            raise BizError("容量必须大于 0")
        open_time = form.get("open_time", "08:00")
        close_time = form.get("close_time", "22:00")
        if open_time >= close_time:
            raise BizError("关闭时间必须晚于开放时间")

        if space_id is None:
            # 新增：随机生成 6 位数字签到码，贴在房间门口供学生签到用。
            space = Space(checkin_code=f"{secrets.randbelow(10**6):06d}")
            db.session.add(space)
            action = "新增空间"
        else:
            space = SpaceService._get(space_id)
            action = "修改空间"
            # 修改不能让已经订好的预约“变得不合法”（FR-03）。
            # 例如已有 6 人的预约，容量就不能改成 4。管理员应先用“临时停用”处理这些预约。
            for r in SpaceService._future_reservations(space.id):
                if (r.people > capacity
                        or r.start_time.strftime("%H:%M") < open_time
                        or r.end_time.strftime("%H:%M") > close_time):
                    raise BizError("修改会影响已有预约，请先通过“临时停用”处理相关预约后再修改")

        space.name, space.campus, space.building, space.room_no = name, campus, building, room_no
        space.capacity = capacity
        space.open_time, space.close_time = open_time, close_time
        # 复选框：勾选了表单里才会有这个键。
        space.has_projector = "has_projector" in form
        space.allow_discussion = "allow_discussion" in form
        space.rules = form.get("rules", "").strip()
        write_log(admin.name, action, f"{name}（{campus} {building} {room_no}，{capacity} 人）")
        return space

    @staticmethod
    @transactional
    def toggle_active(admin, space_id):
        """长期停用 / 重新启用一间空间。停用后学生查不到它。"""
        space = SpaceService._get(space_id)
        if space.is_active and SpaceService._future_reservations(space_id):
            raise BizError("该空间还有未结束的预约，请先通过“临时停用”处理")
        space.is_active = not space.is_active
        write_log(admin.name, "启用空间" if space.is_active else "长期停用空间", space.name)

    @staticmethod
    @transactional
    def delete(admin, space_id):
        """删除空间。采用逻辑删除：只打标记，历史预约仍能显示房间名。"""
        space = SpaceService._get(space_id)
        if SpaceService._future_reservations(space_id):
            raise BizError("该空间还有未结束的预约，不能删除")
        space.is_deleted = True
        write_log(admin.name, "删除空间", space.name)

    @staticmethod
    def _get(space_id):
        space = db.session.get(Space, space_id)
        if space is None or space.is_deleted:
            raise BizError("空间不存在")
        return space

    @staticmethod
    def _future_reservations(space_id):
        """这间房所有还没结束的有效预约。修改、停用、删除空间前都要先看它。"""
        return Reservation.query.filter(
            Reservation.space_id == space_id,
            Reservation.status.in_(ResStatus.ACTIVE),
            Reservation.end_time > Clock.now(),
        ).all()
