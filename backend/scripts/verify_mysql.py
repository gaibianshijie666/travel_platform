"""单独启动临时 MySQL 8，校验真实读写与列级只读授权。不会连接本机已有服务。"""

import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.engines.nl2sql.sql_guard import ALLOWED


def mysql_daemon() -> Path:
    path = (
        os.environ.get("MYSQLD")
        or shutil.which("mysqld")
        or r"C:\Program Files\MySQL\MySQL Server 8.4\bin\mysqld.exe"
    )
    daemon = Path(path).resolve()
    if not daemon.is_file():
        raise SystemExit("请用 MYSQLD 环境变量指定本机 MySQL 8 的 mysqld 可执行文件。")
    return daemon


@contextmanager
def isolated_mysql(directory: Path) -> Iterator[dict[str, str]]:
    if not directory.name.startswith("travel-isolated-") or any(directory.iterdir()):
        raise RuntimeError("Temporary instance requires an empty task directory")
    mysqld = mysql_daemon()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    password = secrets.token_hex(24)
    reader = secrets.token_hex(24)
    writer = secrets.token_hex(24)
    home = directory / "db"
    init = directory / "init.sql"
    init.write_text(f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{password}';\n", encoding="utf-8")
    args = [
        str(mysqld),
        "--no-defaults",
        f"--basedir={mysqld.parents[1]}",
        f"--datadir={home}",
        "--skip-log-bin",
        "--innodb-buffer-pool-size=48M",
        "--mysqlx=OFF",
        "--console",
    ]
    print("Initializing temporary MySQL", flush=True)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with (directory / "mysql.log").open("w", encoding="utf-8") as out:
        subprocess.run(
            [*args, "--initialize-insecure"], check=True, stdout=out, stderr=out, creationflags=flags
        )
        daemon = subprocess.Popen(
            [
                *args,
                "--bind-address=127.0.0.1",
                f"--port={port}",
                f"--init-file={init}",
                f"--secure-file-priv={directory}",
                f"--pid-file={directory / 'demo.pid'}",
            ],
            stdout=out,
            stderr=out,
            creationflags=flags,
        )
        connection = None
        try:
            for _ in range(80):
                if daemon.poll() is not None:
                    raise RuntimeError("Isolated MySQL did not start")
                try:
                    connection = pymysql.connect(
                        host="127.0.0.1",
                        port=port,
                        user="root",
                        password=password,
                        charset="utf8mb4",
                        autocommit=True,
                        connect_timeout=2,
                    )
                    break
                except pymysql.OperationalError:
                    time.sleep(0.4)
            if not connection:
                raise RuntimeError("Isolated MySQL did not accept connections")
            with connection.cursor() as cursor:
                cursor.execute("SELECT @@datadir, VERSION()")
                datadir, version = cursor.fetchone()
                if Path(datadir).resolve() != home.resolve():
                    connection.close()
                    connection = None
                    raise RuntimeError("Unexpected data directory")
                print("Verified temporary instance", version, flush=True)
                cursor.execute("CREATE DATABASE travel_demo CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_cs")
                cursor.execute("CREATE USER 'demo_rw'@'127.0.0.1' IDENTIFIED BY %s", (writer,))
                cursor.execute("CREATE USER 'demo_ro'@'127.0.0.1' IDENTIFIED BY %s", (reader,))
                cursor.execute("GRANT ALL ON travel_demo.* TO 'demo_rw'@'127.0.0.1'")
                env = {
                    **os.environ,
                    "DEMO_ENABLED": "true",
                    "VECTOR_STORE": "chroma",
                    "DATA_DIR": str(directory / "data"),
                    "PAYMENT_MODE": "demo",
                    "SMS_ENABLED": "false",
                    "LLM_API_KEY": "",
                    "DATABASE_URL": f"mysql+pymysql://demo_rw:{writer}@127.0.0.1:{port}/travel_demo?charset=utf8mb4",
                    "DATABASE_URL_READONLY": f"mysql+pymysql://demo_ro:{reader}@127.0.0.1:{port}/travel_demo?charset=utf8mb4",
                }
                subprocess.run([sys.executable, "scripts/init_db.py"], cwd=ROOT, env=env, check=True)
                for table, fields in ALLOWED.items():
                    columns = ", ".join(sorted(fields))
                    cursor.execute(f"GRANT SELECT ({columns}) ON travel_demo.{table} TO 'demo_ro'@'127.0.0.1'")
                cursor.execute("REVOKE ALL ON travel_demo.* FROM 'demo_rw'@'127.0.0.1'")
                cursor.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON travel_demo.* TO 'demo_rw'@'127.0.0.1'")
            yield env
        finally:
            if connection:
                try:
                    with connection.cursor() as cursor:
                        cursor.execute("SHUTDOWN")
                except pymysql.MySQLError:
                    pass
                connection.close()
            try:
                daemon.wait(timeout=15)
            except subprocess.TimeoutExpired:
                daemon.terminate()
                daemon.wait(timeout=15)


if __name__ == "__main__":
    os.environ["ALLOW_REGISTRATION"] = "true"
    with (
        tempfile.TemporaryDirectory(prefix="travel-isolated-") as tmp,
        isolated_mysql(Path(tmp)) as environment,
    ):
        subprocess.run([sys.executable, "scripts/mysql_scenarios.py"], cwd=ROOT, env=environment, check=True)
