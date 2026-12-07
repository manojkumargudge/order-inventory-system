from fastapi import HTTPException, status

from src.core.enums import OrderStatus, PaymentStatus
from src.core.metrics import BUSINESS_OPERATIONS
from src.models.payment import Payment
from src.repositories.idempotency_repository import reserve_key
from src.repositories.order_repository import OrderRepository
from src.repositories.payment_repository import PaymentRepository
from src.schemas.payment import PaymentCreate


class PaymentService:
    """
    Business logic for payment operations.
    """

    def __init__(
        self,
        payment_repository: PaymentRepository,
        order_repository: OrderRepository,
    ):
        self.payment_repository = payment_repository
        self.order_repository = order_repository

    async def create_payment(
        self,
        order_id: int,
        user_id: int,
        payment_data: PaymentCreate,
        idempotency_key: str | None = None,
    ) -> Payment:
        """Create a simulated payment for an owned order."""
        db = self.payment_repository.db
        try:
            reservation = None
            if idempotency_key is not None:
                reservation = await reserve_key(
                    db, user_id, "payment", idempotency_key,
                    {"order_id": order_id, **payment_data.model_dump(mode="json")},
                )
            order = await self.order_repository.get_order_for_update(order_id, user_id)
            if order is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found.")

            existing = await self.payment_repository.get_payment_by_order_id(order_id)
            if existing is not None:
                if reservation is not None and reservation.resource_id == existing.id:
                    await db.commit()
                    return existing
                raise HTTPException(status.HTTP_409_CONFLICT, "Payment already exists for this order.")
            if order.status not in {OrderStatus.PENDING, OrderStatus.CONFIRMED}:
                raise HTTPException(status.HTTP_409_CONFLICT, "Order cannot accept a payment.")

            payment = await self.payment_repository.create_payment(order, payment_data.payment_method)
            if reservation is not None:
                reservation.resource_id = payment.id
            await db.commit()
            BUSINESS_OPERATIONS.labels("payment_created").inc()
            return payment
        except Exception:
            await db.rollback()
            raise

    async def get_payment_by_id(
        self,
        payment_id: int,
        user_id: int | None = None,
    ) -> Payment:
        """
        Get payment by ID.
        """

        payment = await self.payment_repository.get_payment_by_id(
            payment_id, user_id
        )

        if payment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Payment not found.",
            )

        return payment

    async def get_payment_by_order_id(
        self,
        order_id: int,
    ):
        """
        Get payment by order ID.
        """

        payment = (
            await self.payment_repository.get_payment_by_order_id(
                order_id
            )
        )

        if payment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Payment not found.",
            )

        return payment

    async def update_payment_status(
        self,
        payment_id: int,
        payment_status: PaymentStatus,
        transaction_id: str | None = None,
    ) -> Payment:
        """Apply an administrator's simulated transition under the order lock."""
        db = self.payment_repository.db
        try:
            payment = await self.get_payment_by_id(payment_id)
            order = await self.order_repository.get_order_for_update(payment.order_id)
            if order is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found.")
            await db.refresh(payment)
            allowed = {
                PaymentStatus.PENDING: {PaymentStatus.SUCCESS, PaymentStatus.FAILED},
                PaymentStatus.SUCCESS: {PaymentStatus.REFUNDED},
            }
            if payment_status not in allowed.get(payment.status, set()):
                raise HTTPException(status.HTTP_409_CONFLICT, "Invalid simulated payment transition.")
            if order.status == OrderStatus.CANCELLED and payment_status == PaymentStatus.SUCCESS:
                raise HTTPException(status.HTTP_409_CONFLICT, "Cancelled orders cannot accept payments.")
            await self.payment_repository.update_payment_status(payment, payment_status, transaction_id)
            await db.commit()
            BUSINESS_OPERATIONS.labels("payment_status_updated").inc()
            return payment
        except Exception:
            await db.rollback()
            raise
