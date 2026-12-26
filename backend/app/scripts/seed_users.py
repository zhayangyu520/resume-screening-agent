"""本地开发演示账号初始化脚本。

职责：开发/演示环境初始化默认用户的脚本。
上游调用方：本地环境和部署初始化命令。
下游依赖：SessionLocal、auth 服务、UserRole。
"""

from app.core.config import settings
from app.db.session import SessionLocal
from app.schemas.contracts import UserRole
from app.services.auth import create_user, get_user_by_username

DEMO_USERS = [
    ("recruiter", "Recruiter@123", UserRole.RECRUITER),
    ("reviewer", "Reviewer@123", UserRole.REVIEWER),
    ("admin", "Admin@123", UserRole.ADMIN),
]


def seed_users() -> None:
    """幂等创建三个演示账号；已存在的用户不会被覆盖。

    参数：无。
    返回：
    - None。
    【被谁调用】：模块内部/入口调用
    【调用了谁】：RuntimeError, SessionLocal, get_user_by_username, create_user, print
    """

    if settings.environment == "production":
        raise RuntimeError("禁止在生产环境写入默认演示账号")
    with SessionLocal() as db:
        for username, password, role in DEMO_USERS:
            if get_user_by_username(db, username) is None:
                create_user(db, username, password, role)
                print(f"已创建演示用户：{username} ({role.value})")
            else:
                print(f"演示用户已存在：{username}")


if __name__ == "__main__":
    seed_users()
