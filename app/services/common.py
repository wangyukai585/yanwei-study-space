"""各个服务类共用的小工具：业务异常、事务装饰器、发通知、写日志。"""

import threading
from functools import wraps

from app.clock import Clock
from app.models import AuditLog, Notification, db


class BizError(Exception):
    """业务错误。

    凡是“用户操作不符合规则”的情况（时段冲突、配额已满、不在签到窗口……）
    服务层都抛出这个异常，并带上一句给用户看的中文提示。
    路由层捕获后把提示显示在页面上。
    这样“判断规则”和“显示错误”分在两层，互不干扰。
    """


# 全局写锁：保证同一时刻只有一个“写操作”在执行。
# 为什么需要？假设两个学生同时抢同一间房：
#   甲：检查房间空闲 → 是     乙：检查房间空闲 → 是
#   甲：写入预约             乙：写入预约      → 一间房被订了两次！
# 加锁后，“检查 + 写入”变成一个不可打断的整体，乙必须等甲做完再检查，
# 这时乙会发现房间已被占用。对应需求 NFR-02（并发下只有一个人能成功）。
# 用 RLock（可重入锁）是因为一个写操作内部可能调用另一个带锁的操作。
_write_lock = threading.RLock()


def transactional(func):
    """事务装饰器：加在每个“会修改数据”的服务方法上。

    作用有两个：
    1. 先拿到全局写锁，避免并发冲突（见上面的说明）；
    2. 方法正常结束就提交（commit），中途抛出任何异常就回滚（rollback），
       保证一次操作里的多处修改“要么全部成功，要么全部不做”。
       例如取消预约要同时改预约状态、记违约分、给候补者发机会，
       不能出现“预约取消了但分没记上”的半截状态。
    """

    @wraps(func)
    def wrapper(*args, **kwargs):
        with _write_lock:
            try:
                result = func(*args, **kwargs)
                db.session.commit()
                return result
            except Exception:
                db.session.rollback()
                raise

    return wrapper


def notify(user_id, content):
    """给某个用户发一条站内通知（只是加入当前事务，由调用方统一提交）。"""
    db.session.add(Notification(user_id=user_id, content=content, created_at=Clock.now()))


def write_log(actor, action, detail=""):
    """写一条操作日志。actor 是操作者姓名，定时任务写“系统”。"""
    db.session.add(AuditLog(actor=actor, action=action, detail=detail, created_at=Clock.now()))


def fmt(start, end):
    """把时段格式化成“12-11 14:00~16:00”，通知和日志里统一用这个写法。"""
    return f"{start.strftime('%m-%d %H:%M')}~{end.strftime('%H:%M')}"
