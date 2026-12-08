import pytest
from earnsphere.service import normalize_method, parse_amount


def test_parse_amount_exact_decimal():
    assert str(parse_amount("12.30")) == "12.30"


@pytest.mark.parametrize("value", ["0", "-1", "abc", "NaN", "Infinity"])
def test_parse_amount_rejects_invalid(value):
    with pytest.raises(ValueError):
        parse_amount(value)


def test_payment_methods_normalize():
    assert normalize_method("Bank Transfer") == "bank_transfer"
    assert normalize_method("bKash") == "bkash"


def test_payment_method_rejects_unknown():
    with pytest.raises(ValueError):
        normalize_method("made-up-wallet")
