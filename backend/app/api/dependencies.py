from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.connections import database_engine
from app.core.security import decode_access_token
from app.models.operator import Operator
from app.models.device_assignment import DeviceAssignment


SessionFactory = async_sessionmaker(database_engine, expire_on_commit=False)
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token")


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionFactory() as session:
        yield session


async def get_current_operator(
    token: Annotated[str, Depends(oauth2_scheme)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Operator:
    try:
        claims = decode_access_token(token)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Authentication is not configured") from exc
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid access token") from exc

    try:
        operator_id = int(claims["sub"])
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid access token") from exc

    operator = await session.scalar(
        select(Operator).where(
            Operator.id == operator_id,
            Operator.is_active.is_(True),
        )
    )
    if operator is None:
        raise HTTPException(status_code=401, detail="Operator is inactive or unknown")
    return operator


def require_roles(*roles: str):
    async def dependency(
        operator: Annotated[Operator, Depends(get_current_operator)],
    ) -> Operator:
        if operator.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient operator role")
        return operator

    return dependency


async def enforce_assigned_device_access(
    request: Request,
    operator: Annotated[Operator, Depends(get_current_operator)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    if operator.role == "Admin":
        return
    device_id = request.path_params.get("device_id") or request.query_params.get(
        "device_id"
    )
    if not device_id:
        return
    assigned = await session.scalar(
        select(DeviceAssignment.id).where(
            DeviceAssignment.device_id == device_id,
            DeviceAssignment.operator_id == operator.id,
        )
    )
    if assigned is None:
        raise HTTPException(status_code=403, detail="Device is not assigned to this operator")
