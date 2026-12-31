"""仅供明确配置的独立业务库使用，交互式创建工作人员。不会写入演示订单。"""

import argparse
import getpass
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--username", required=True)
    parser.add_argument("--role", choices=["admin", "operator"], required=True)
    args = parser.parse_args()
    from sqlalchemy import func, select

    from app.api.auth import SHARED
    from app.config import settings
    from app.core.db import engine, transaction
    from app.core.permissions import ROLES
    from app.core.security import hash_password
    from app.models import AuditLog, Base, Role, User

    if settings.demo_enabled or engine.dialect.name != "mysql":
        raise SystemExit("需要 DEMO_ENABLED=false 和独立 MySQL。")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{3,31}", args.username) or args.username.lower() in SHARED:
        raise SystemExit("请使用非演示账号，4–32 位英文字母、数字、下划线或短横线。")
    password = getpass.getpass("新账号密码（12 至 128 位） ")
    if not 12 <= len(password.strip()) <= 128 or password != getpass.getpass("再次输入密码 "):
        raise SystemExit("密码不符合要求或输入不一致。")
    digest = hash_password(password)
    Base.metadata.create_all(engine)
    with transaction() as db:
        if db.scalar(select(User.id).where(func.lower(User.username).in_(SHARED | {args.username.lower()}))):
            raise SystemExit("数据库已有同名账号或存在共享演示账号，停止创建。")
        roles = {r.code: r for r in db.scalars(select(Role))}
        for code, (label, perms) in ROLES.items():
            if code not in roles:
                roles[code] = Role(name=label, code=code, permissions=perms)
                db.add(roles[code])
        staff = User(username=args.username, name=args.username, role=roles[args.role], password_hash=digest)
        db.add(staff)
        db.flush()
        db.add(AuditLog(user_id=staff.id, action="staff.provision", detail={"role": args.role}))
    print("工作人员已创建。请在后台核对权限并发布酒店退订条款。")


if __name__ == "__main__":
    main()
