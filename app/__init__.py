"""应用工厂：创建并配置 Flask 应用。

整个系统分三层，调用方向只能从上到下：
    routes（路由层）   接收浏览器请求、取出表单参数、渲染页面
        ↓ 调用
    services（服务层） 实现全部业务规则，是系统的核心
        ↓ 调用
    models（模型层）   定义数据表，负责读写数据库

分层的好处：规则只写在服务层一处；测试时可以不启动浏览器，直接调用服务层。
"""

from pathlib import Path

from flask import Flask, g, request, session

from app.clock import Clock
from app.models import Notification, User, db

# 数据库文件放在项目根目录下的 instance/yanwei.db
BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB = f"sqlite:///{BASE_DIR / 'instance' / 'yanwei.db'}"


def create_app(database_uri=DEFAULT_DB, with_seed=True):
    """创建应用。

    写成函数而不是全局变量，是为了让测试可以传入一个临时数据库，
    每个测试都从干净的数据开始，互不影响。
    """
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "yanwei-course-demo"  # 用于给登录会话（Cookie）签名；课程演示用固定值
    app.config["SQLALCHEMY_DATABASE_URI"] = database_uri
    (BASE_DIR / "instance").mkdir(exist_ok=True)

    # 把数据库对象和应用绑定，并在首次运行时自动建表。
    db.init_app(app)
    with app.app_context():
        db.create_all()
        if with_seed:
            from app.seed import seed_demo_data
            seed_demo_data()  # 数据库为空时写入演示账号和空间

    # 注册三组路由（蓝图 Blueprint 就是“一组相关网址”的打包）。
    from app.routes.admin import admin_bp
    from app.routes.auth import auth_bp
    from app.routes.student import student_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(admin_bp)

    @app.before_request
    def before_every_request():
        """每个请求到达具体路由之前，先做两件事。"""
        if request.endpoint == "static":
            return  # 加载 CSS 文件不需要下面的处理

        # 1. 惰性清理：把到期的未签到、该结束的预约、超时的候补处理掉，
        #    保证接下来页面看到的都是最新状态（详见 task_service.py）。
        from app.services.task_service import TaskService
        TaskService.run_due_tasks()

        # 2. 根据会话里保存的用户编号查出当前登录用户，放进 g。
        #    g 是 Flask 提供的“本次请求内的全局变量”，路由和模板都能读到。
        user_id = session.get("user_id")
        g.user = db.session.get(User, user_id) if user_id else None

    @app.context_processor
    def inject_common_variables():
        """给所有页面模板提供公共变量：当前时间、时钟偏移、未读通知数。"""
        unread = 0
        if g.get("user"):
            unread = Notification.query.filter_by(user_id=g.user.id, is_read=False).count()
        return {"now": Clock.now(), "clock_offset": Clock.offset_minutes(), "unread_count": unread}

    return app
