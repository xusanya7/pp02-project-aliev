"""Расчёт цены для каталога «Мир рыбалки»."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

DISCOUNT_PERCENT = 25
DISCOUNT_HIGHLIGHT_THRESHOLD = 15
LARGE_DISCOUNT_THRESHOLD = 30


def calculate_discount(old_price, new_price):
    """Вычислить процент снижения цены с защитой от деления на ноль."""
    old = Decimal(str(old_price))
    new = Decimal(str(new_price))
    return (old - new) / old * 100 if old != 0 else Decimal(0)


def discount_color(discount):
    """Вернуть цвет, соответствующий размеру скидки."""
    if discount > LARGE_DISCOUNT_THRESHOLD:
        return '#9A3412'
    if discount > DISCOUNT_HIGHLIGHT_THRESHOLD:
        return '#2E8B57'
    return None


def calculate_price(amount, percent=DISCOUNT_PERCENT):
    """Проверить цену и скидку, затем округлить результат до копеек."""
    try:
        price = Decimal(str(amount))
        rate = Decimal(str(percent))
    except (ValueError, InvalidOperation) as error:
        raise ValueError("Цена и скидка должны быть числами.") from error
    if not price.is_finite() or not rate.is_finite() or price < 0 or not 0 <= rate <= 100:
        raise ValueError("Цена должна быть неотрицательной, скидка — от 0 до 100%.")
    return (price * (1 - rate / 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
