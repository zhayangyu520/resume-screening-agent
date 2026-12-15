"""本地开发演示账号初始化脚本。"""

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
    """幂等创建三个演示账号；已存在的用户不会被覆盖。"""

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
