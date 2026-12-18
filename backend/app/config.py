"""全局配置：全部通过环境变量注入，方便 Docker 部署。"""
import os
import secrets
from pathlib import Path

DATA_DIR = Path(os.getenv("HW_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "homewatch.db"
STATIC_DIR = Path(os.getenv("HW_STATIC_DIR", Path(__file__).resolve().parent.parent / "static"))

# 首次启动时的管理员密码（之后可在网页中修改）
ADMIN_USER = os.getenv("HW_ADMIN_USER", "admin")
ADMIN_PASSWORD = os.getenv("HW_ADMIN_PASSWORD", "admin")

# 历史数据保留天数
RETENTION_DAYS = int(os.getenv("HW_RETENTION_DAYS", "7"))
# 默认轮询间隔（秒）
DEFAULT_INTERVAL = int(os.getenv("HW_DEFAULT_INTERVAL", "10"))
# 登录会话有效期（小时）
SESSION_HOURS = int(os.getenv("HW_SESSION_HOURS", "168"))
# 自动 HTTPS 端口（用于浏览器麦克风语音对讲等安全上下文能力；设为 0 关闭）
HTTPS_PORT = int(os.getenv("HW_HTTPS_PORT", "8443"))
ACTIVE_HTTPS_PORT: int | None = None


def _load_secret() -> str:
    """密钥用于签发登录令牌及加密设备凭据。优先环境变量，否则在数据目录持久化生成。"""
    env = os.getenv("HW_SECRET_KEY")
    if env:
        return env
    f = DATA_DIR / "secret.key"
    if f.exists():
        return f.read_text().strip()
    key = secrets.token_urlsafe(48)
    f.write_text(key)
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return key


SECRET_KEY = _load_secret()
