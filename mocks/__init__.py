"""离线 mock 层：mock 模式（pytest --env=mock）下替代真实环境与浏览器

- platform.py：内存版被测平台（登录 / 应用 / 发布 / 制品 / 权限模板）
- context.py：MockBrowserContext / MockPage 等浏览器替身
- services.py：与 testservices 接口一致的 mock 服务
"""

from mocks.context import MockBrowserContext, MockPage
from mocks.platform import MockPlatform, get_platform, reset_platform
from mocks.services import (
    MockAppApi,
    MockAppService,
    MockAuthService,
    MockDeploymentService,
    MockIDECommonService,
    MockLoginPageService,
)

__all__ = [
    "MockAppApi",
    "MockAppService",
    "MockAuthService",
    "MockBrowserContext",
    "MockDeploymentService",
    "MockIDECommonService",
    "MockLoginPageService",
    "MockPage",
    "MockPlatform",
    "get_platform",
    "reset_platform",
]
