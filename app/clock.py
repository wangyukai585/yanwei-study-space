"""系统时钟。

整个系统获取“现在几点”都必须调用 Clock.now()，而不是直接用 datetime.now()。

为什么要多包一层？
本系统很多规则和时间有关（签到窗口、未签到释放、候补 10 分钟确认期）。
现场演示时不可能真的等 15 分钟看“未签到”，所以设计了一个“演示时钟”：
管理员可以把系统时间拨快 N 分钟，系统时间 = 真实时间 + 偏移量。
偏移量存在数据库 Setting 表里，重启程序也不会丢。
自动化测试同样靠它来模拟“时间流逝”。
"""

from datetime import datetime, timedelta

from app.models import Setting, db

OFFSET_KEY = "clock_offset_minutes"  # Setting 表中保存偏移量的键名


class Clock:
    """可调的系统时钟。类里全是静态方法，使用时直接写 Clock.now()。"""

    @staticmethod
    def offset_minutes():
        """读取当前偏移了多少分钟；从没调过就是 0。"""
        row = db.session.get(Setting, OFFSET_KEY)
        return int(row.value) if row else 0

    @staticmethod
    def now():
        """系统当前时间 = 真实时间 + 偏移量。去掉微秒，方便比较和显示。"""
        real_now = datetime.now().replace(microsecond=0)
        return real_now + timedelta(minutes=Clock.offset_minutes())

    @staticmethod
    def advance(minutes):
        """把系统时间拨快 minutes 分钟（在原有偏移上累加）。"""
        Clock._save(Clock.offset_minutes() + minutes)

    @staticmethod
    def reset():
        """恢复为真实时间。"""
        Clock._save(0)

    @staticmethod
    def _save(total_minutes):
        """把偏移量写回数据库：有记录就更新，没有就新建。"""
        row = db.session.get(Setting, OFFSET_KEY)
        if row is None:
            row = Setting(key=OFFSET_KEY, value="0")
            db.session.add(row)
        row.value = str(total_minutes)
        db.session.commit()
