from decimal import Decimal

from src.core.enums import OrderStatus, PaymentStatus
from src.core.metrics import BUSINESS_OPERATIONS
from src.models.order import Order
from src.models.order_item import OrderItem
from src.models.product import Product
from src.repositories.idempotency_repository import reserve_key
from src.repositories.order_repository import OrderRepository
from src.repositories.payment_repository import PaymentRepository
from src.repositories.product_repository import ProductRepository
from src.schemas.order import OrderCreate
from src.services.order_status_service import OrderStatusService


class OrderService:
    """
    Order business logic.
    """

    def __init__(
        self,
        order_repository: OrderRepository,
        product_repository: ProductRepository,
    ):
        self.order_repository = order_repository
        self.product_repository = product_repository

    async def create_order(
        self,
        user_id: int,
        order_data: OrderCreate,
        idempotency_key: str | None = None,
    ) -> Order:
        """
        Create a new order.
        """

        db = self.order_repository.db
        try:
            reservation = None
            if idempotency_key is not None:
                reservation = await reserve_key(
                    db, user_id, "order", idempotency_key, order_data.model_dump(mode="json")
                )
                if reservation.resource_id is not None:
                    existing = await self.order_repository.get_order_by_id_and_user(
                        reservation.resource_id, user_id
                    )
                    if existing is None:
                        raise RuntimeError("Idempotent order could not be retrieved.")
                    return existing

            total_amount = Decimal("0.00")

            requested_quantities: dict[int, int] = {}

            for item in order_data.items:
                requested_quantities[item.product_id] = (
                    requested_quantities.get(item.product_id, 0)
                    + item.quantity
                )

            products_by_id: dict[int, Product] = {}

            for product_id, quantity in sorted(requested_quantities.items()):
                product = await self.product_repository.get_by_id_for_update(
                    product_id
                )

                if product is None:
                    raise ValueError(
                        f"Product with ID {product_id} does not exist."
                    )

                if not await self.product_repository.has_sufficient_stock(
                    product,
                    quantity,
                ):
                    raise ValueError(
                        f"Insufficient stock for product '{product.name}'."
                    )

                products_by_id[product_id] = product

            total_amount = sum(
                (products_by_id[item.product_id].price * item.quantity for item in order_data.items),
                total_amount,
            )
            if total_amount > Decimal("99999999.99"):
                raise ValueError("Order total exceeds the supported maximum.")

            order = Order(
                user_id=user_id,
                total_amount=total_amount,
                status=OrderStatus.PENDING,
            )

            order = await self.order_repository.create_order(order)

            for item in order_data.items:
                product = products_by_id[item.product_id]

                order_item = OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    quantity=item.quantity,
                    price=product.price,
                )

                await self.order_repository.create_order_item(
                    order_item
                )

                await self.product_repository.decrease_stock(
                    product,
                    item.quantity,
                )

            if reservation is not None:
                reservation.resource_id = order.id

            created_order = await self.order_repository.get_order_by_id(
                order.id
            )

            if created_order is None:
                raise RuntimeError(
                    f"Order {order.id} was created but could not be retrieved."
                )

            await db.commit()
            BUSINESS_OPERATIONS.labels("order_created").inc()
            return created_order

        except Exception:
            await self.order_repository.db.rollback()
            raise

    async def get_order_by_id(
        self,
        order_id: int,
        user_id: int,
    ) -> Order | None:
        """
        Get an order by its ID for the current user.
        """

        return await self.order_repository.get_order_by_id_and_user(
            order_id,
            user_id,
        )

    async def get_orders_by_user(
        self,
        user_id: int,
        offset: int,
        limit: int,
    ) -> list[Order]:
        """
        Get all orders belonging to a user.
        """

        return await self.order_repository.get_orders_by_user(user_id, offset, limit)

    async def cancel_order(self, order_id: int, user_id: int) -> Order | None:
        return await self.update_order_status(order_id, OrderStatus.CANCELLED, user_id=user_id)

    async def update_order_status(
        self,
        order_id: int,
        new_status: OrderStatus,
        *,
        user_id: int | None = None,
    ) -> Order | None:
        """Apply a transition while holding the order lock. A user scope is for owner cancellation."""
        db = self.order_repository.db
        try:
            order = await self.order_repository.get_order_for_update(order_id, user_id)
            if order is None:
                await db.rollback()
                return None

            if user_id is not None and (
                new_status != OrderStatus.CANCELLED or order.status != OrderStatus.PENDING
            ):
                raise ValueError("Customers can only cancel their own pending orders.")
            OrderStatusService.validate_transition(order.status, new_status)

            if new_status == OrderStatus.CANCELLED:
                payment = await PaymentRepository(db).get_payment_by_order_id(order_id)
                if payment is not None and payment.status == PaymentStatus.SUCCESS:
                    raise ValueError("Refund the simulated payment before cancelling the order.")
                if payment is not None and payment.status == PaymentStatus.PENDING:
                    payment.status = PaymentStatus.FAILED

                quantities: dict[int, int] = {}
                for item in order.order_items:
                    quantities[item.product_id] = quantities.get(item.product_id, 0) + item.quantity
                for product_id, quantity in sorted(quantities.items()):
                    product = await self.product_repository.get_by_id_for_update(product_id)
                    if product is None:
                        raise RuntimeError("An order item references a missing product.")
                    await self.product_repository.increase_stock(product, quantity)

            order.status = new_status
            await self.order_repository.save(order)
            await db.commit()
            BUSINESS_OPERATIONS.labels("order_status_updated").inc()
            return order
        except Exception:
            await db.rollback()
            raise
