from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.dependencies import get_current_user, require_admin
from src.core.enums import PaymentStatus
from src.db.session import get_db
from src.models.user import User
from src.repositories.order_repository import OrderRepository
from src.repositories.payment_repository import PaymentRepository
from src.schemas.identifiers import DatabaseId
from src.schemas.payment import PaymentCreate, PaymentResponse
from src.services.payment_service import PaymentService

async def require_order_owner(
    db: AsyncSession,
    order_id: int,
    current_user: User,
) -> None:
    order = await OrderRepository(db).get_order_by_id_and_user(
        order_id, current_user.id,
    )
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found.",
        )


router = APIRouter(
    prefix="/payments",
    tags=["Simulated payments"],
)


def get_payment_service(
    db: AsyncSession,
) -> PaymentService:
    return PaymentService(
        payment_repository=PaymentRepository(db),
        order_repository=OrderRepository(db),
    )


@router.post(
    "/{order_id}",
    response_model=PaymentResponse,
    status_code=201,
)
async def create_payment(
    order_id: DatabaseId,
    payment_data: PaymentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, min_length=1, max_length=128, pattern=r"^[!-~]+$"),
):
    """
    Create a payment for an order.
    """

    service = get_payment_service(db)

    return await service.create_payment(
        order_id,
        current_user.id,
        payment_data,
        idempotency_key,
    )


@router.get(
    "/{payment_id}",
    response_model=PaymentResponse,
)
async def get_payment(
    payment_id: DatabaseId,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get payment by ID.
    """

    service = get_payment_service(db)

    return await service.get_payment_by_id(payment_id, current_user.id)


@router.get(
    "/order/{order_id}",
    response_model=PaymentResponse,
)
async def get_payment_by_order(
    order_id: DatabaseId,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get payment by order ID.
    """

    service = get_payment_service(db)

    await require_order_owner(db, order_id, current_user)
    return await service.get_payment_by_order_id(order_id)


@router.patch(
    "/{payment_id}/success",
    response_model=PaymentResponse,
)
async def mark_payment_success(
    payment_id: DatabaseId,
    transaction_id: str = Query(min_length=1, max_length=255),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Record simulated success using an operator-supplied reference.
    """

    service = get_payment_service(db)

    return await service.update_payment_status(
        payment_id,
        PaymentStatus.SUCCESS,
        transaction_id,
    )


@router.patch(
    "/{payment_id}/failed",
    response_model=PaymentResponse,
)
async def mark_payment_failed(
    payment_id: DatabaseId,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Record simulated failure.
    """

    service = get_payment_service(db)

    return await service.update_payment_status(
        payment_id,
        PaymentStatus.FAILED,
    )


@router.patch(
    "/{payment_id}/refund",
    response_model=PaymentResponse,
)
async def refund_payment(
    payment_id: DatabaseId,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin()),
):
    """
    Record a simulated refund.
    """

    service = get_payment_service(db)

    return await service.update_payment_status(
        payment_id,
        PaymentStatus.REFUNDED,
    )