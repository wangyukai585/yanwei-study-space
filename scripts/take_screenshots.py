"""自动走一遍演示流程并截图，用于文档配图（需要先启动服务并安装 playwright）。

用法：python run.py --reset 启动服务后，另开终端运行 python scripts/take_screenshots.py
流程：甲预约 → 乙候补 → 甲取消 → 乙确认转正 → 乙签到 → 丙未签到被记分 → 管理员停用与查看。
截图保存在 docs/screenshots/。
"""

from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:5050"
OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)

# 演示日：如果现在已过中午，就用明天，保证 14:00 的时段还没到。
real_now = datetime.now()
day = real_now.date() if real_now.hour < 12 else real_now.date() + timedelta(days=1)
DAY = day.strftime("%Y-%m-%d")
advanced = 0  # 已经把系统时钟拨快了多少分钟


def login(page, username, password):
    page.goto(f"{BASE}/logout")
    page.fill("input[name=username]", username)
    page.fill("input[name=password]", password)
    page.click("button")


def shot(page, name):
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)
    print("已保存", name)


def search(page, start, end, people="4", room_name=None, action=None):
    """打开查询页；如果给了 room_name 和 action，就点击那一行的按钮。"""
    page.goto(f"{BASE}/?date={DAY}&start={start}&end={end}&people={people}")
    if room_name:
        page.locator("tr", has_text=room_name).get_by_role("button", name=action).click()


def set_clock(page, hour, minute):
    """以管理员身份把系统时间拨到演示日的 hour:minute。"""
    global advanced
    target = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
    minutes = int((target - datetime.now()).total_seconds() // 60) + 1 - advanced
    login(page, "admin", "admin123")
    page.fill("input[name=minutes]", str(minutes))
    page.click("button[value=advance]")
    advanced += minutes


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=2).new_page()
    page.on("dialog", lambda d: d.accept())  # 自动点掉“确定取消吗”这类确认框

    page.goto(f"{BASE}/login")
    shot(page, "01-登录")

    # 甲预约研讨室 A 14~16；管理员停用研讨室 B；乙查询看到三种状态。
    login(page, "stu1", "123456")
    search(page, "14:00", "16:00", room_name="研讨室 A", action="预约")
    shot(page, "03-个人中心-预约成功")

    login(page, "admin", "admin123")
    page.goto(f"{BASE}/admin/closures")
    page.select_option("select[name=space_id]", label="研讨室 B（闵行校区 主图书馆 B202）")
    page.fill("input[name=date]", DAY)
    page.select_option("select[name=start]", "13:00")
    page.select_option("select[name=end]", "17:00")
    page.fill("input[name=reason]", "投影仪故障维修")
    page.click("button[value=confirm]")

    login(page, "stu2", "123456")
    search(page, "14:00", "16:00")
    shot(page, "02-查询空间-三种状态")
    search(page, "14:00", "16:00", room_name="研讨室 A", action="加入候补")
    shot(page, "04-个人中心-候补排队中")

    # 甲取消 → 乙获得机会 → 乙确认。
    login(page, "stu1", "123456")
    page.goto(f"{BASE}/me")
    page.get_by_role("button", name="取消").click()
    login(page, "stu2", "123456")
    page.goto(f"{BASE}/me")
    shot(page, "05-个人中心-候补待确认")
    page.get_by_role("button", name="确认机会").click()

    # 丙预约研讨室 C 14~15，之后不来签到。
    login(page, "stu3", "123456")
    search(page, "14:00", "15:00", people="2", room_name="研讨室 C", action="预约")

    # 时间拨到 13:55：乙可以签到了。
    set_clock(page, 13, 55)
    login(page, "stu2", "123456")
    page.goto(f"{BASE}/me")
    shot(page, "06-个人中心-签到窗口")
    page.fill("input[name=code]", "100001")
    page.get_by_role("button", name="签到").click()
    shot(page, "07-个人中心-使用中")

    # 时间拨到 14:16：丙超过签到截止，被系统记未签到 2 分。
    set_clock(page, 14, 16)
    login(page, "stu3", "123456")
    page.goto(f"{BASE}/me")
    shot(page, "08-个人中心-未签到记分")

    # 管理端各页面。
    login(page, "admin", "admin123")
    page.goto(f"{BASE}/admin/reservations?date={DAY}")
    shot(page, "09-管理端-预约总览")
    page.goto(f"{BASE}/admin/spaces")
    shot(page, "10-管理端-空间管理")
    page.goto(f"{BASE}/admin/closures")
    page.select_option("select[name=space_id]", label="研讨室 A（闵行校区 主图书馆 B201）")
    page.fill("input[name=date]", DAY)
    page.select_option("select[name=start]", "14:00")
    page.select_option("select[name=end]", "18:00")
    page.fill("input[name=reason]", "空调检修")
    page.click("button[value=preview]")
    shot(page, "11-管理端-停用影响预览")
    page.goto(f"{BASE}/admin/penalties")
    shot(page, "12-管理端-违约处理")
    page.goto(f"{BASE}/admin/logs")
    shot(page, "13-管理端-操作日志")

    # 手机宽度下的查询页，验证响应式布局。
    mobile = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2).new_page()
    login(mobile, "stu1", "123456")
    search(mobile, "18:00", "19:00", people="2")
    shot(mobile, "14-手机端-查询空间")

    browser.close()
