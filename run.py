"""程序入口。运行方式：python run.py，然后浏览器打开 http://127.0.0.1:5050

加 --reset 参数会清空数据库并恢复演示数据：python run.py --reset
"""

import sys

from app import create_app
from app.models import db

app = create_app()

if __name__ == "__main__":
    if "--reset" in sys.argv:
        # 演示前用：删掉所有表再重建，回到只有演示账号和空间的初始状态。
        from app.seed import seed_demo_data
        with app.app_context():
            db.drop_all()
            db.create_all()
            seed_demo_data()
        print("数据库已重置为演示初始状态。")
    app.run(host="127.0.0.1", port=5050, debug=False)
