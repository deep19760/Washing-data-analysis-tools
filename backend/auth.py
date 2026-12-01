# 简单会话认证：账号来自环境变量，会话 token 存内存
# 默认 wash / 123456，可通过 AUTH_USER / AUTH_PASS 覆盖
import hmac
import os
import secrets
import time

AUTH_USER = os.environ.get('AUTH_USER', 'wash')
AUTH_PASS = os.environ.get('AUTH_PASS', '123456')
SESSION_TTL = 24 * 3600          # 登录有效期 24 小时
COOKIE_NAME = 'wash_sid'

_sessions = {}                   # token -> 过期时间戳


def check_credentials(username, password):
    ok_user = hmac.compare_digest(str(username), AUTH_USER)
    ok_pass = hmac.compare_digest(str(password), AUTH_PASS)
    return ok_user and ok_pass


def create_session():
    _purge()
    token = secrets.token_urlsafe(32)
    _sessions[token] = time.time() + SESSION_TTL
    return token


def valid_session(token):
    if not token:
        return False
    exp = _sessions.get(token)
    if exp is None:
        return False
    if exp < time.time():
        _sessions.pop(token, None)
        return False
    return True


def destroy_session(token):
    _sessions.pop(token, None)


def _purge():
    now = time.time()
    for token in [t for t, exp in _sessions.items() if exp < now]:
        _sessions.pop(token, None)
