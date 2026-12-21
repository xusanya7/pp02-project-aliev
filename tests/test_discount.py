from decimal import Decimal

import pytest

from src.app.discount import calculate_price


@pytest.mark.parametrize(("price", "percent", "expected"), [
    ("1990", 25, "1492.50"),
    ("19.99", 25, "14.99"),
    ("0.02", 25, "0.02"),
    ("100.00", 100, "0.00"),
    ("10.00", 0, "10.00"),
])
def test_discount_amount(price, percent, expected):
    assert calculate_price(price, percent) == Decimal(expected)


@pytest.mark.parametrize(("price", "percent"), [
    ("", 25), (None, 25), ("NaN", 25), ("Infinity", 25),
    ("-1", 25), ("1", -1), ("1", 101),
])
def test_discount_invalid_input(price, percent):
    with pytest.raises(ValueError):
        calculate_price(price, percent)
