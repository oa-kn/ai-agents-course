"""Початковий стан для сценарію захисту (НЕ для lab2_verify.py — той запускається на порожній базі).

    python -m libdesk.seed --db var/libdesk.sqlite
"""

import argparse
from datetime import date, timedelta

from . import config
from .loans import LoanIn, Store


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--db", default=str(config.VAR_DIR / "libdesk.sqlite"))
    args = p.parse_args()
    config.VAR_DIR.mkdir(exist_ok=True)
    store = Store(args.db)
    if store.count():
        print(f"База {args.db} уже має {store.count()} видач — нічого не додаю.")
        return
    today = date.today()
    # навчальні читачі; назви книг — реальні видання, персональних даних немає
    store.create_loan(LoanIn(reader_id="R-2001", title="Вища математика. Підручник", category="textbook"), "seed")
    store.create_loan(LoanIn(reader_id="R-3003", title="Місто", category="fiction"), "seed",
                      issued_on=today - timedelta(days=40))          # прострочена — читач-боржник
    for loan in store.list_loans():
        print(loan)


if __name__ == "__main__":
    main()
