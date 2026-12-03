"""Literais do exportador para MySQL (a exportação em si é conferida com dados reais; não há MySQL nos testes)."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from nucleo.util import literal_mysql as literal


def test_literal():
    assert literal(None) == "NULL" and literal(True) == "1" and literal(False) == "0"
    assert literal(Decimal("1234.50")) == "1234.50" and literal(7) == "7"
    assert literal("D'ÁVILA \\ x\ny") == r"'D\'ÁVILA \\ x\ny'"
    assert literal(date(2026, 9, 1)) == "'2026-09-01'"
    brasilia = timezone(timedelta(hours=-3))
    assert literal(datetime(2026, 11, 28, 21, 7, 53, 789643, tzinfo=brasilia)) == "'2026-11-29 00:07:53.789643'"
