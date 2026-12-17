'''平台登录令牌的签发与校验。

令牌采用标准 HS256 JWT：``sub`` 为用户标识，``iat`` / ``exp`` 为秒级
时间戳。实现只依赖标准库，入口层其他部分不关心令牌的编码细节。
'''

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import time
from typing import Any

_B64URL = re.compile(r'^[A-Za-z0-9_-]+$')
_HEADER = {'alg': 'HS256', 'typ': 'JWT'}


class InvalidToken(Exception):
    '''令牌格式不合法、验签失败或已过期。'''


def issue_access_token(
    user_id: str, secret: str, ttl_seconds: int
) -> str:
    '''为用户签发带过期时间的访问令牌。'''

    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError('user_id must not be empty')
    now = int(time.time())
    header = _encode_json(_HEADER)
    payload = _encode_json(
        {'sub': user_id, 'iat': now, 'exp': now + int(ttl_seconds)}
    )
    signing_input = f'{header}.{payload}'
    return f'{signing_input}.{_sign(signing_input, secret)}'


def verify_access_token(token: str, secret: str) -> str:
    '''校验令牌并返回其中的用户标识。'''

    header_segment, payload_segment, signature = _split(token)
    try:
        header = json.loads(_decode_segment(header_segment).decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise InvalidToken('malformed access token') from None
    if not isinstance(header, dict) or header.get('alg') != 'HS256':
        raise InvalidToken('unsupported access token algorithm')

    signing_input = f'{header_segment}.{payload_segment}'
    expected = _sign(signing_input, secret)
    if not hmac.compare_digest(expected, signature):
        raise InvalidToken('invalid access token signature')

    try:
        payload = json.loads(_decode_segment(payload_segment).decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise InvalidToken('malformed access token') from None
    if not isinstance(payload, dict):
        raise InvalidToken('malformed access token')

    subject = payload.get('sub')
    if not isinstance(subject, str) or not subject.strip():
        raise InvalidToken('access token subject is missing')
    expiration = payload.get('exp')
    if not _is_timestamp(expiration):
        raise InvalidToken('access token expiration is missing')
    if time.time() >= float(expiration):
        raise InvalidToken('access token has expired')
    issued_at = payload.get('iat')
    if issued_at is not None and not _is_timestamp(issued_at):
        raise InvalidToken('access token issue time is invalid')
    return subject


def _split(token: str) -> tuple[str, str, str]:
    if not isinstance(token, str):
        raise InvalidToken('malformed access token')
    parts = token.split('.')
    if len(parts) != 3 or any(not part for part in parts):
        raise InvalidToken('malformed access token')
    return parts[0], parts[1], parts[2]


def _sign(signing_input: str, secret: str) -> str:
    if not isinstance(secret, str) or not secret:
        raise InvalidToken('token secret is not configured')
    digest = hmac.new(
        secret.encode('utf-8'),
        signing_input.encode('ascii'),
        hashlib.sha256,
    ).digest()
    return _encode_segment(digest)


def _encode_json(value: dict[str, Any]) -> str:
    raw = json.dumps(value, separators=(',', ':'), ensure_ascii=False)
    return _encode_segment(raw.encode('utf-8'))


def _encode_segment(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _decode_segment(segment: str) -> bytes:
    if not _B64URL.fullmatch(segment):
        raise InvalidToken('malformed access token')
    try:
        return base64.urlsafe_b64decode(
            segment + '=' * (-len(segment) % 4)
        )
    except (binascii.Error, ValueError):
        raise InvalidToken('malformed access token') from None


def _is_timestamp(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value == value
        and value not in (float('inf'), float('-inf'))
    )
