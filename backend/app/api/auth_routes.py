from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_operator, get_session, require_roles
from app.core.config import settings
from app.core.security import create_access_token, verify_secret, hash_secret
from app.models.operator import Operator
from app.schemas.control import AccountSetup, LoginRequest, OperatorCreate, TokenResponse


router = APIRouter(prefix="/api/auth", tags=["authentication"])


@router.get("/setup-status")
async def setup_status(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, bool]:
    operator = await session.scalar(select(Operator).limit(1))
    return {"needs_setup": operator is None}


@router.post("/setup", status_code=status.HTTP_201_CREATED)
async def setup_account(
    request: AccountSetup,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, int | str]:
    existing_operator = await session.scalar(select(Operator).limit(1))
    if existing_operator is not None:
        raise HTTPException(status_code=409, detail="Account setup has already completed")

    existing_username = await session.scalar(
        select(Operator).where(Operator.username == request.username)
    )
    if existing_username is not None:
        raise HTTPException(status_code=409, detail="Username already exists")

    operator = Operator(
        username=request.username,
        password_hash=hash_secret(request.password.get_secret_value()),
        role="Admin",
    )
    session.add(operator)
    await session.commit()
    await session.refresh(operator)
    return {"id": operator.id, "username": operator.username, "role": operator.role}


@router.post("/token", response_model=TokenResponse)
async def login(
    request: LoginRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TokenResponse:
    operator = await session.scalar(
        select(Operator).where(Operator.username == request.username)
    )
    if (
        operator is None
        or not operator.is_active
        or not verify_secret(request.password.get_secret_value(), operator.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        token = create_access_token(str(operator.id), operator.role)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Authentication is not configured") from exc
    return TokenResponse(
        access_token=token,
        expires_in=settings.ACCESS_TOKEN_TTL_MINUTES * 60,
        role=operator.role,
    )


@router.post("/operators", status_code=status.HTTP_201_CREATED)
async def create_operator(
    request: OperatorCreate,
    session: Annotated[AsyncSession, Depends(get_session)],
    _: Annotated[Operator, Depends(require_roles("Admin"))],
) -> dict[str, int | str]:
    existing = await session.scalar(
        select(Operator).where(Operator.username == request.username)
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="Username already exists")

    operator = Operator(
        username=request.username,
        password_hash=hash_secret(request.password.get_secret_value()),
        role=request.role,
    )
    session.add(operator)
    await session.commit()
    await session.refresh(operator)
    return {"id": operator.id, "username": operator.username, "role": operator.role}
