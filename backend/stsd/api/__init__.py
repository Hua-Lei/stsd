'''HTTP 入口层。

它依赖各业务模块的门面与读模型，业务模块不反向依赖它。
'''

from stsd.api.app import create_app

__all__ = ['create_app']
