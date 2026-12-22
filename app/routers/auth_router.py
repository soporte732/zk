"""Authentication endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.auth import (
    authenticate_admin,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.database import db_cursor

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


@router.post("/login")
def login(body: LoginRequest):
    if not authenticate_admin(body.username, body.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos",
        )
    return {
        "access_token": create_access_token(body.username),
        "token_type": "bearer",
        "username": body.username,
    }


@router.get("/me")
def me(username: str = Depends(get_current_user)):
    return {"username": username}


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest, username: str = Depends(get_current_user)
):
    if len(body.new_password) < 6:
        raise HTTPException(
            status_code=400, detail="La nueva contraseña debe tener al menos 6 caracteres"
        )
    with db_cursor() as cur:
        cur.execute("SELECT password_hash FROM admin_users WHERE username = ?", (username,))
        row = cur.fetchone()
        if not row or not verify_password(body.current_password, row["password_hash"]):
            raise HTTPException(status_code=400, detail="Contraseña actual incorrecta")
        cur.execute(
            "UPDATE admin_users SET password_hash = ? WHERE username = ?",
            (hash_password(body.new_password), username),
        )
    return {"ok": True, "message": "Contraseña actualizada"}
