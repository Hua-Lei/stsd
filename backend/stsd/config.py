'''
应用配置与数据库连接的辅助函数。
'''

import logging
import secrets
import sqlite3

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

logger = logging.getLogger(__name__)

_ephemeral_auth_secret: str | None = None


def _generate_auth_secret() -> str:
    '''本地未配置密钥时生成一次进程级随机密钥。'''

    global _ephemeral_auth_secret
    if _ephemeral_auth_secret is None:
        _ephemeral_auth_secret = secrets.token_urlsafe(32)
    logger.warning(
        'STSD_AUTH_SECRET is not set; using an ephemeral secret for '
        'this process. Set it in production to keep tokens valid '
        'across restarts.'
    )
    return _ephemeral_auth_secret


class DbSettings(BaseSettings):
    '''从环境变量读取：STSD_DB_URL。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    db_url: str = 'sqlite:///stsd.db'


class StorageSettings(BaseSettings):
    '''从环境变量读取：STSD_FILE_ROOT，实现文件内容的存放目录。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    file_root: str = '.stsd/files'


class ExportSettings(BaseSettings):
    '''从环境变量读取：STSD_EXPORT_ROOT，研判导出文件的根目录。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    export_root: str = '.stsd/exports'


class ApiSettings(BaseSettings):
    '''HTTP 服务监听配置：STSD_API_HOST / STSD_API_PORT。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    api_host: str = '127.0.0.1'
    api_port: int = 8000


class AuthSettings(BaseSettings):
    '''平台令牌配置：STSD_AUTH_SECRET / STSD_AUTH_TTL_SECONDS。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    auth_secret: str = Field(default_factory=_generate_auth_secret)
    auth_ttl_seconds: int = 86400

    @field_validator('auth_secret')
    @classmethod
    def _require_secret(cls, value: str) -> str:
        return value if value.strip() else _generate_auth_secret()


class ExecutionSettings(BaseSettings):
    '''执行器运行时配置：本地/Docker、沙箱目录、租约与超时。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    work_root: str = '.stsd/exec'
    revision_timeout: float = 300.0
    lease_seconds: float = 600.0
    poll_interval: float = 0.2
    worker_concurrency: int = 2
    http_timeout: float = 4.0
    runtime: str = 'local'
    docker_image: str = 'python'
    docker_network: str | None = None
    k6_bin: str = 'k6'
    k6_docker_image: str = 'grafana/k6'
    k6_max_vus: int = 100
    k6_max_duration_seconds: float = 120.0
    k6_auto_download: bool = True
    k6_cache_dir: str = '.stsd/tools/k6'
    k6_download_base_url: str = 'https://github.com/grafana/k6/releases/download'


class LLMSettings(BaseSettings):
    '''模型服务配置：STSD_LLM_PROTOCOL / STSD_LLM_BASE_URL /
    STSD_LLM_API_KEY / STSD_LLM_MODEL / STSD_LLM_TIMEOUT /
    STSD_LLM_MAX_TOKENS / STSD_LLM_CONFIG_PATH。

    这些值只是运行时配置文件不存在时的初值；前端保存的配置优先。
    '''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    llm_protocol: str = 'openai'
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str = ''
    llm_timeout: float = 30.0
    llm_max_tokens: int = 4096
    llm_config_path: str = '.stsd/llm.json'


class AgentRuntimeSettings(BaseSettings):
    '''Agent 运行时阈值：STSD_MAX_STEPS / STSD_INLINE_REFERENCE_LIMIT /
    STSD_DOCS_CHAR_LIMIT / STSD_TOOL_OUTPUT_CHAR_LIMIT /
    STSD_STALE_TURN_SECONDS。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    max_steps: int = 10
    inline_reference_limit: int = 5
    docs_char_limit: int = 20_000
    tool_output_char_limit: int = 4_000
    stale_turn_seconds: float = 300.0


def get_engine(url: str | None = None) -> Engine:
    '''url 缺省时取 STSD_DB_URL。测试可传 "sqlite://" 得到内存库。'''
    db_url = url or DbSettings().db_url
    parsed = make_url(db_url)
    is_sqlite = parsed.get_backend_name() == 'sqlite'
    is_sqlite_file = is_sqlite and parsed.database not in (None, '', ':memory:')
    engine = create_engine(
        db_url,
        connect_args={'check_same_thread': False} if is_sqlite else {},
    )
    if is_sqlite:
        # 每个连接都要设置外键和写锁等待，租约线程与主线程共用 SQLite。
        @event.listens_for(engine, 'connect')
        def _configure_sqlite(dbapi_conn: sqlite3.Connection, _) -> None:
            dbapi_conn.execute('PRAGMA foreign_keys=ON')
            dbapi_conn.execute('PRAGMA busy_timeout=5000')
            if is_sqlite_file:
                dbapi_conn.execute('PRAGMA journal_mode=WAL')
                dbapi_conn.execute('PRAGMA synchronous=NORMAL')
    return engine


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    '''提交后不让对象过期，这样工作单元关闭会话后，调用方仍能读取返回的实体。'''
    return sessionmaker(bind=engine or get_engine(), expire_on_commit=False)
