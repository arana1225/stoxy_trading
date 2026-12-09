"""
FastAPI dependency: get_current_user.

Usage in a router:
    from services.auth.deps import get_current_user, UserClaims
    from fastapi import Depends

    @router.get("/my-endpoint")
    async def my_endpoint(user: UserClaims = Depends(get_current_user)):
        return {"user_id": user.id}
"""
from fastapi import HTTPException, Request

from services.auth.middleware import UserClaims


def get_current_user(request: Request) -> UserClaims:
    """Return the verified user from request state (set by SupabaseJWTMiddleware)."""
    user: UserClaims | None = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "unauthorized", "message": "Authentication required"},
        )
    return user
