"""Результат 2: адаптер календаря клініки — інтеграційна межа між інструментами та зовнішнім API.

Адаптер знає про HTTP, обмеження часу очікування (timeout), коди відповідей і повторні спроби (retry).
Інструменти отримують від нього лише `ToolResult` з одним із трьох результатів:

- ok      — календар відповів і дані є;
- failed  — дію точно не виконано (немає з'єднання, 503, 404, 409, 422);
- unknown — запит міг виконатися, але відповіді немає (обмеження часу очікування після надсилання).

Читання повторюємо обмежену кількість разів із паузою, що росте; створення запису адаптер сам не
повторює: повтор можливий лише з тим самим ключем ідемпотентності (idempotency key) — це вирішує booking.py.
"""

from __future__ import annotations

import random
import time
from datetime import date
from typing import Callable

import httpx

from .config import CLINIC_BASE_URL
from .results import ToolResult

# Обмеження часу очікування: з'єднання — 2 с, відповідь — 5 с. Без них запит може чекати безкінечно.
TIMEOUT = httpx.Timeout(5.0, connect=2.0)
READ_ATTEMPTS = 3            # перша спроба + два повтори
BASE_DELAY_S = 0.5           # пауза перед першим повтором; далі вдвічі довша, плюс випадкова складова
MAX_RETRY_AFTER_S = 5        # якщо календар просить чекати довше, не чекаємо в розмові, а чесно відмовляємо


def make_http(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """HTTP-клієнт до календаря. У практичній transport — імітація з clinic_api.py."""
    return httpx.Client(base_url=CLINIC_BASE_URL, timeout=TIMEOUT, transport=transport)


def retry_after(response: httpx.Response) -> int | None:
    """Заголовок Retry-After у секундах, якщо календар його надіслав."""
    value = response.headers.get("Retry-After")
    return int(value) if value and value.isdigit() else None


def _error_of(response: httpx.Response) -> str:
    try:
        return response.json().get("error") or f"http_{response.status_code}"
    except ValueError:
        return f"http_{response.status_code}"


MESSAGES = {
    "not_found": "Не знайдено в календарі клініки",
    "unknown_service": "Такої послуги в календарі немає",
    "not_bookable_online": "Онлайн-запису на цю послугу немає, лише за телефоном",
    "slot_taken": "Це вікно вже зайняте; оберіть інше",
    "no_free_slots": "Вільних вікон на цей день немає",
    "unknown_slot": "Такого вікна в календарі немає",
    "pet_not_owned": "Тварина не належить цьому власнику",
    "idempotency_key_conflict": "Той самий ключ ідемпотентності вже використано для інших даних",
}


class ClinicClient:
    """Адаптер календаря. sleep і rand підставляють тести, щоб перевірити паузи без очікування."""

    def __init__(self, http: httpx.Client, sleep: Callable[[float], None] = time.sleep,
                 rand: Callable[[], float] = random.random):
        self.http = http
        self.sleep = sleep
        self.rand = rand
        self.pauses: list[float] = []          # паузи останніх повторів — для журналу й тестів
        self.attempts = 0                      # спроб в останньому читанні

    def _delay(self, attempt: int) -> float:
        """Пауза перед повтором номер attempt (1, 2, …): 0,5 с, 1 с, … плюс до 50 % випадкової складової."""
        return BASE_DELAY_S * 2 ** (attempt - 1) * (1 + 0.5 * self.rand())

    def _get(self, path: str, params: dict | None = None) -> ToolResult:
        """Читання з обмеженим повтором. Скиньте self.pauses і self.attempts, далі до READ_ATTEMPTS спроб:
        - відповідь не 503 — одразу self._read_result(response), без повторів (200 або остаточна помилка);
        - виняток httpx (немає з'єднання, обмеження часу) або 503 — тимчасовий збій: якщо спроби ще є,
          пауза self._delay(attempt), запишіть її в self.pauses і викличте self.sleep(pause);
        - спроби вичерпано — ToolResult.failed("unavailable", …, retry_after_s=60), а не порожні дані.
        self.attempts — номер останньої спроби.
        """
        raise NotImplementedError("Реалізуйте ClinicClient._get (результат 2)")

    @staticmethod
    def _read_result(response: httpx.Response) -> ToolResult:
        if response.status_code == 200:
            return ToolResult.ok(response.json())
        error = _error_of(response)
        return ToolResult.failed(error, MESSAGES.get(error, "Календар відхилив запит"))

    def free_slots(self, service_id: str, day: date) -> ToolResult:
        result = self._get("/slots", params={"service_id": service_id, "day": day.isoformat()})
        if result.outcome == "ok":
            return ToolResult.ok(result.data["slots"])
        return result

    def appointment(self, appointment_id: str) -> ToolResult:
        return self._get(f"/appointments/{appointment_id}")

    def create_appointment(self, body: dict, idempotency_key: str) -> ToolResult:
        """Одна спроба створити запис із заголовком Idempotency-Key. Сам адаптер створення НЕ повторює.
        Три результати:
        - httpx.ConnectError / ConnectTimeout — запит не дійшов: failed("unavailable");
        - інші httpx.TimeoutException і TransportError — запит міг виконатися: unknown("timeout" …);
        - 200/201 — ok з даними запису і полем replayed (заголовок відповіді Idempotent-Replayed: true);
          503 — failed("unavailable"); інші 5xx — unknown("server_error"); 4xx — failed з кодом
          помилки з тіла відповіді (_error_of) і повідомленням з MESSAGES.
        """
        raise NotImplementedError("Реалізуйте ClinicClient.create_appointment (результат 2)")
