"""跨模块的业务时钟与脱敏。"""

import re
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

BEIJING = timezone(timedelta(hours=8))
CENT = Decimal("0.01")


def now() -> datetime:
    return datetime.now(UTC).astimezone(BEIJING).replace(tzinfo=None, microsecond=0)


def today() -> date:
    return now().date()


def redact(text: str) -> str:
    return re.sub(r"(?<![0-9A-Za-z])(1[3-9]\d)[- ]?\d{4}[- ]?(\d{4})(?!\d)", r"\1****\2", text)


class BusinessError(ValueError):
    """只放可以直接展示给用户的业务提示。"""


def money(value: object) -> Decimal:
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or not Decimal("0") < amount <= Decimal("99999999.99"):
            raise BusinessError("请输入大于零的有效金额。")
        if amount != amount.quantize(CENT):
            raise BusinessError("金额最多保留两位小数。")
        return amount.quantize(CENT)
    except InvalidOperation as exc:
        raise BusinessError("请输入有效的金额。") from exc
