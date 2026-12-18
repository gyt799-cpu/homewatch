"""安全相关：密码哈希、登录令牌签发、设备凭据加密。"""
import base64
import hashlib
import hmac
import json
import secrets
import time

from cryptography.fernet import Fernet, InvalidToken

from .config import SECRET_KEY, SESSION_HOURS

_fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(("enc:" + SECRET_KEY).encode()).digest()))
_sign_key = hashlib.sha256(("sign:" + SECRET_KEY).encode()).digest()


# ---------- 密码 ----------
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return f"pbkdf2${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return hmac.compare_digest(dk.hex(), h)


# ---------- 令牌 ----------
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue_token(username: str, pwd_version: str) -> str:
    payload = {"u": username, "v": pwd_version[-8:], "exp": int(time.time()) + SESSION_HOURS * 3600}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_sign_key, body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def parse_token(token: str) -> dict | None:
    try:
        body, sig = token.split(".")
        expect = _b64(hmac.new(_sign_key, body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expect):
            return None
        payload = json.loads(_unb64(body))
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception:
        return None


# ---------- 凭据加密 ----------
def encrypt(text: str | None) -> str:
    if not text:
        return ""
    return _fernet.encrypt(text.encode()).decode()


def decrypt(text: str | None) -> str:
    if not text:
        return ""
    try:
        return _fernet.decrypt(text.encode()).decode()
    except InvalidToken:
        return ""
