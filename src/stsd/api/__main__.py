'''以开发方式启动 HTTP 服务：``python -m stsd.api``。'''

from __future__ import annotations

import uvicorn

from stsd.api.app import create_app
from stsd.config import ApiSettings


def main() -> None:
    settings = ApiSettings()
    uvicorn.run(
        create_app(),
        host=settings.api_host,
        port=settings.api_port,
    )


if __name__ == '__main__':
    main()
