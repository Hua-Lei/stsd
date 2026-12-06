'''用户密码的哈希与校验。

只使用标准库：PBKDF2-HMAC-SHA256，每个密码独立随机盐。对外保存的形状是
``pbkdf2_sha256$迭代次数$盐$摘要``，不保存明文密码。
'''

from __future__ import annotations

import hashlib
import hmac
import secrets

from .errors import InvalidArgument

_ALGORITHM = 'pbkdf2_sha256'
_ITERATIONS = 210_000
_SALT_BYTES = 16


def hash_password(password: str) -> str:
    '''把明文密码转换成可持久化的哈希字符串。'''

    if not isinstance(password, str) or not password:
        raise InvalidArgument('password must not be empty')
    salt = secrets.token_hex(_SALT_BYTES)
    digest = hashlib.pbkdf2_hmac(
        'sha256',
        password.encode('utf-8'),
        salt.encode('ascii'),
        _ITERATIONS,
    )
    return f'{_ALGORITHM}${_ITERATIONS}${salt}${digest.hex()}'


def verify_password(password: str, encoded: str) -> bool:
    '''明文密码与已保存的哈希是否匹配；格式损坏时返回 False。'''

    if not isinstance(password, str) or not isinstance(encoded, str):
        return False
    try:
        algorithm, iterations, salt, expected = encoded.split('$', 3)
        if algorithm != _ALGORITHM:
            return False
        rounds = int(iterations)
        if rounds < 1:
            return False
        digest = hashlib.pbkdf2_hmac(
            'sha256',
            password.encode('utf-8'),
            salt.encode('ascii'),
            rounds,
        )
    except (ValueError, UnicodeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)
