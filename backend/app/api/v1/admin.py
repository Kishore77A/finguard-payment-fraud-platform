from fastapi import APIRouter, Depends

from app.api.deps import require_role
from app.models.enums import UserRole
from app.models.user import User

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/ping")
def admin_ping(admin: User = Depends(require_role(UserRole.ADMIN))) -> dict[str, str]:
    """Placeholder that proves role-based access works; replaced by real admin endpoints later."""
    return {"message": f"hello admin {admin.full_name}"}
