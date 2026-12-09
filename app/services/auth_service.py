"""认证服务：登录校验。对应用例 UC-01 登录系统。"""

from app.models import User
from app.services.common import BizError


class AuthService:
    """服务类不保存任何状态，所以方法都是静态方法，直接用 AuthService.login(...) 调用。"""

    @staticmethod
    def login(username, password):
        """校验账号密码，成功返回用户对象，失败抛 BizError。

        账号不存在和密码错误故意返回同一句提示，
        这样别人无法通过提示试探出“哪些账号是存在的”。
        """
        user = User.query.filter_by(username=username).first()
        if user is None or not user.check_password(password):
            raise BizError("账号或密码错误")
        return user
