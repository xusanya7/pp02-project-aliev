"""Exercise for pairs 29–30. Operational catalog prices are unchanged."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def calculate_price(amount, percent=25):
    try:
        price = Decimal(str(amount))
        rate = Decimal(str(percent))
    except (ValueError, InvalidOperation) as error:
        raise ValueError("Цена и скидка должны быть числами.") from error
    if not price.is_finite() or not rate.is_finite() or price < 0 or not 0 <= rate <= 100:
        raise ValueError("Цена должна быть неотрицательной, скидка — от 0 до 100%.")
    return (price * (1 - rate / 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
