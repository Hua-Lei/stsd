"""进程实例标识。

多进程部署时，结果库里的 ``RUNNING`` 记录需要知道“是谁在跑”。启动清理和
超时扫描只能回收**所属进程已经失联**的记录，不能回收其他存活进程正在跑的执行。

标识在进程启动时生成一次，包含主机名、PID 和随机后缀，避免 PID 复用导致的
误判。它不参与业务规则，只用于归属判断与排障。
"""

from __future__ import annotations

import os
import socket
from uuid import uuid4

INSTANCE_ID = f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"
