'''
应用配置与数据库连接的辅助函数。
'''

import sqlite3

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker


class DbSettings(BaseSettings):
    '''从环境变量读取：STSD_DB_URL。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    db_url: str = 'sqlite:///stsd.db'


class StorageSettings(BaseSettings):
    '''从环境变量读取：STSD_FILE_ROOT，实现文件内容的存放目录。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    file_root: str = '.stsd/files'


class ApiSettings(BaseSettings):
    '''HTTP 服务监听配置：STSD_API_HOST / STSD_API_PORT。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    api_host: str = '127.0.0.1'
    api_port: int = 8000


class ExecutionSettings(BaseSettings):
    '''执行器运行时配置：本地/Docker、沙箱目录、租约与超时。'''
    model_config = SettingsConfigDict(env_prefix='STSD_')

    work_root: str = '.stsd/exec'
    revision_timeout: float = 300.0
    lease_seconds: float = 60.0
    poll_interval: float = 1.0
    runtime: str = 'local'
    docker_image: str = 'python'
    docker_network: str | None = None


def get_engine(url: str | None = None) -> Engine:
    '''url 缺省时取 STSD_DB_URL。测试可传 "sqlite://" 得到内存库。'''
    db_url = url or DbSettings().db_url
    is_sqlite = make_url(db_url).get_backend_name() == 'sqlite'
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
    return engine


def get_session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    '''提交后不让对象过期，这样工作单元关闭会话后，调用方仍能读取返回的实体。'''
    return sessionmaker(bind=engine or get_engine(), expire_on_commit=False)
