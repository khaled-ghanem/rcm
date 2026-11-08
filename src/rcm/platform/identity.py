"""Platform-owner authorization is shared without importing product training or clinical controllers."""
from fastapi import Depends, Request

from rcm.api.security import ApiError, User, require_role


def require_owner(request: Request, user: User = Depends(require_role("admin"))) -> User:
    platform = request.app.state.settings.platform_tenant
    if not platform or user.tenant_id != platform or user.console != "admin":
        raise ApiError(403, "not_owner", "Only Teriaq's owner console can do this")
    return user
