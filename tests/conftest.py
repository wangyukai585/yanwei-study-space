"""测试公共配置。pytest 会自动加载本文件，里面的 fixture 可以被所有测试直接使用。

两个关键做法：
1. 每个测试用一个全新的临时数据库，测试之间互不影响；
2. 用“假时钟”代替真实时间：把 Clock.now 换成返回固定时间的函数，
   测试里想让时间走多久就走多久（例如瞬间跳到 15 分钟后），结果完全可重复。
"""

from datetime import datetime, timedelta

import pytest

from app import create_app
from app.clock import Clock
from app.models import Space, User, db

# 所有测试的“现在”都从这个时刻开始：2026-12-14（周一）上午 9 点。
BASE_NOW = datetime(2026, 12, 14, 9, 0)


class FakeClock:
    """假时钟：保存一个可以随意修改的“当前时间”。"""

    def __init__(self):
        self.current = BASE_NOW

    def set(self, hour, minute=0, second=0, day_offset=0):
        """把时间设到（基准日 + day_offset 天）的某时某分。"""
        self.current = BASE_NOW.replace(hour=hour, minute=minute, second=second) + timedelta(days=day_offset)

    def forward(self, **kwargs):
        """让时间向前走一段，例如 clock.forward(minutes=15)。"""
        self.current += timedelta(**kwargs)


@pytest.fixture
def app(tmp_path, monkeypatch):
    """创建一个使用临时数据库的应用，并在测试期间保持应用上下文。"""
    application = create_app(f"sqlite:///{tmp_path / 'test.db'}")
    with application.app_context():
        yield application


@pytest.fixture
def clock(app, monkeypatch):
    """启用假时钟。monkeypatch 会在测试结束后自动把 Clock.now 恢复原样。"""
    fake = FakeClock()
    monkeypatch.setattr(Clock, "now", staticmethod(lambda: fake.current))
    return fake


@pytest.fixture
def users(app):
    """按账号取出演示用户，测试里写 users["stu1"] 即可。"""
    return {u.username: u for u in User.query.all()}


@pytest.fixture
def room(app):
    """研讨室 A：容量 6 人，开放 08:00~22:00，签到码 100001。大多数测试都用它。"""
    return Space.query.filter_by(name="研讨室 A").one()


def at(hour, minute=0, day_offset=0):
    """生成基准日某个时刻的 datetime，让测试代码读起来像“14 点到 16 点”。"""
    return BASE_NOW.replace(hour=hour, minute=minute) + timedelta(days=day_offset)


def refresh(obj):
    """从数据库重新读取对象的最新状态。"""
    db.session.refresh(obj)
    return obj
