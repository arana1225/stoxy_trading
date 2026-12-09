"""
Multi-Account / Family View router — P3.5

GET  /family/links                              → list owned + member links
POST /family/links/invite                       → invite a member
POST /family/links/accept                       → member accepts via consent token
POST /family/links/{link_id}/revoke            → revoke a link
GET  /family/consolidated                       → consolidated holdings + risk
POST /family/consolidated/refresh              → force rebuild
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from services.auth.deps import get_current_user
from services.auth.middleware import UserClaims

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/family", tags=["family"])


class InviteRequest(BaseModel):
    member_user_id: str
    display_name: str = ""


class AcceptRequest(BaseModel):
    consent_token: str


@router.get("/links")
def get_family_links(user: UserClaims = Depends(get_current_user)):
    try:
        from services.family.view import get_family_links
        return get_family_links(user.id)
    except Exception as exc:
        logger.error("get_family_links failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/links/invite")
def invite_member(req: InviteRequest, user: UserClaims = Depends(get_current_user)):
    if req.member_user_id == user.id:
        raise HTTPException(status_code=400, detail="Cannot invite yourself.")
    try:
        from services.family.view import invite_family_member
        return invite_family_member(user.id, req.member_user_id, req.display_name)
    except Exception as exc:
        logger.error("invite_family_member failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/links/accept")
def accept_invite(req: AcceptRequest, user: UserClaims = Depends(get_current_user)):
    try:
        from services.family.view import accept_family_invite
        return accept_family_invite(user.id, req.consent_token)
    except Exception as exc:
        logger.error("accept_family_invite failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/links/{link_id}/revoke")
def revoke_link(link_id: int, user: UserClaims = Depends(get_current_user)):
    try:
        from services.family.view import revoke_family_link
        return revoke_family_link(user.id, link_id)
    except Exception as exc:
        logger.error("revoke_family_link failed: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/consolidated")
def get_consolidated(
    force_refresh: bool = False,
    user: UserClaims = Depends(get_current_user),
):
    try:
        from services.family.view import get_family_consolidated
        return get_family_consolidated(user.id, force_refresh=force_refresh)
    except Exception as exc:
        logger.error("get_family_consolidated failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/consolidated/refresh")
def refresh_consolidated(user: UserClaims = Depends(get_current_user)):
    try:
        from services.family.view import get_family_consolidated
        return get_family_consolidated(user.id, force_refresh=True)
    except Exception as exc:
        logger.error("refresh_family_consolidated failed user_id=%s: %s", user.id, exc)
        raise HTTPException(status_code=500, detail=str(exc))
