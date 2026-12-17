'''接口测试共用的认证夹具：注册、登录与 Bearer 头。'''

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from stsd.api.auth import issue_access_token


def bearer(token: str) -> dict[str, str]:
    return {'Authorization': f'Bearer {token}'}


def register_user(
    client: TestClient,
    name: str,
    email: str,
    password: str = 'pw-1',
) -> dict[str, Any]:
    response = client.post(
        '/api/users',
        json={'name': name, 'password': password, 'email': email},
    )
    if response.status_code != 201:
        raise AssertionError(response.text)
    return response.json()


def login_headers(
    client: TestClient, email: str, password: str = 'pw-1'
) -> dict[str, str]:
    response = client.post(
        '/api/users/login',
        json={'email': email, 'password': password},
    )
    if response.status_code != 200:
        raise AssertionError(response.text)
    return bearer(response.json()['access_token'])


def register_and_login(
    client: TestClient,
    name: str = 'Alice',
    email: str = 'alice@example.com',
    password: str = 'pw-1',
) -> tuple[dict[str, str], dict[str, Any]]:
    user = register_user(client, name, email, password)
    return login_headers(client, email, password), user


def add_project_member(
    client: TestClient,
    project_id: str,
    owner_headers: dict[str, str],
    name: str,
    email: str,
    password: str = 'pw-1',
) -> tuple[dict[str, str], dict[str, Any]]:
    user = register_user(client, name, email, password)
    response = client.post(
        f'/api/projects/{project_id}/members',
        headers=owner_headers,
        json={'user_id': user['user_id']},
    )
    if response.status_code != 201:
        raise AssertionError(response.text)
    return login_headers(client, email, password), user


def issue_headers(app: Any, actor_id: str) -> dict[str, str]:
    '''为已存在的应用上下文签发令牌，供替换了业务门面的入口层测试使用。'''

    auth = app.state.context.auth
    return bearer(
        issue_access_token(
            actor_id, auth.auth_secret, auth.auth_ttl_seconds
        )
    )
