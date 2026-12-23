import asyncio
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import auth_rate_limit, demo_guest_limit
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.schemas.user import LoginRequest, TokenResponse, UserCreate, UserResponse
from app.services.demo import DemoUnavailableError, create_guest

router = APIRouter()


async def _find_user(db: AsyncSession, email: str) -> User | None:
    # Accounts made before emails were saved in lower case can still log in
    result = await db.execute(select(User).where(func.lower(User.email) == email).order_by(User.created_at))
    return result.scalars().first()


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth_rate_limit)],
)
async def register_user(
    user_in: UserCreate, db: Annotated[AsyncSession, Depends(get_db)]
):
    """Register a new user."""
    if not settings.REGISTRATION_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is disabled on this server. Use the demo instead.",
        )

    already_exists = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="User with this email already exists",
    )
    if await _find_user(db, user_in.email):
        raise already_exists

    new_user = User(
        email=user_in.email,
        hashed_password=await asyncio.to_thread(hash_password, user_in.password),
        company_name=user_in.company_name,
    )
    db.add(new_user)
    try:
        await db.commit()
    except IntegrityError:
        # The same form was sent twice at the same time
        raise already_exists
    await db.refresh(new_user)

    return new_user


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(auth_rate_limit)])
async def login(
    login_data: LoginRequest, db: Annotated[AsyncSession, Depends(get_db)]
):
    """Authenticate user and return a JWT token."""
    user = await _find_user(db, login_data.email)

    # Checking a password takes about 0.2 s of CPU, which would stop all other requests
    if not user or not await asyncio.to_thread(verify_password, login_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is deactivated",
        )

    access_token = create_access_token(subject=str(user.id))

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": user,
    }


@router.post("/demo", response_model=TokenResponse, dependencies=[Depends(auth_rate_limit), Depends(demo_guest_limit)])
async def start_demo(db: Annotated[AsyncSession, Depends(get_db)]):
    """Create a temporary guest account with the sample documents and return its token."""
    try:
        guest = await create_guest(db)
    except DemoUnavailableError as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))

    access_token = create_access_token(
        subject=str(guest.id), expires_delta=timedelta(hours=settings.DEMO_GUEST_TTL_HOURS)
    )
    return {"access_token": access_token, "token_type": "bearer", "user": guest}
