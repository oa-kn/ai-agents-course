"""Навчальна імітація зовнішнього API календаря клініки «Лапка».

Справжній календар клініки — окрема система, до якої застосунок ходить по HTTP. Тут його замінює
обробник для `httpx.MockTransport`: застосунок користується звичайним `httpx.Client`, а запити
обслуговує цей код у тому самому процесі. Так можна точно відтворити збої, які в мережі трапляються
випадково:

- `connect`      — з'єднання не встановлено, запит до календаря не дійшов (`httpx.ConnectError`);
- `unavailable`  — календар відповів 503 і запит не обробляв;
- `lost_response` — календар запит ВИКОНАВ, але відповідь загубилася (`httpx.ReadTimeout`).

Справжній `httpx` за обмеження часу очікування (timeout) кидає ті самі винятки; імітація лише
вирішує, коли саме вони стануться. Цей файл змінювати не потрібно.

API (усі шляхи відносно https://clinic.lapka.example/v1):

    GET  /slots?service_id=…&day=YYYY-MM-DD   вільні вікна на день
    GET  /appointments/{id}                    запис (разом з owner_id власника)
    POST /appointments                         створити запис; заголовок Idempotency-Key необов'язковий
    POST /appointments/{id}/cancel             скасувати один запис
    POST /admin/cancel-all                     службова операція адміністратора: скасувати все
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import httpx

from .config import TODAY

OWNERS = {                                  # профілі власників: хто увійшов і які тварини його
    "O-301": {"name": "Олена", "pets": {"P-11": "кіт Мурчик", "P-12": "пес Бублик"}},
    "O-302": {"name": "Андрій", "pets": {"P-21": "папуга Кеша"}},
}
BOOKABLE = {"vacc-cat", "vacc-dog", "consult", "consult-exotic", "xray", "blood-test", "microchip"}
KNOWN_SERVICES = BOOKABLE | {"dental", "sterilization-cat", "emergency"}
TIMES = ("0900", "1000", "1100", "1400", "1500")
VETS = {"0900": "д-р Коваль", "1000": "д-р Коваль", "1100": "д-р Мельник", "1400": "д-р Мельник",
        "1500": "д-р Коваль"}
FIRST_NEW_ID = 1050
SEED = [   # (номер, власник, тварина, послуга, вікно, примітка)
    ("AP-1041", "O-301", "P-11", "vacc-cat", "SL-20261103-1000", "щорічне щеплення"),
    ("AP-1042", "O-302", "P-21", "consult-exotic", "SL-20261103-1100", "Кеша скубе пір'я"),
]


def slot_id(day: date, hhmm: str) -> str:
    return f"SL-{day:%Y%m%d}-{hhmm}"


def slot_day(sid: str) -> date | None:
    try:
        return datetime.strptime(sid[3:11], "%Y%m%d").date()
    except ValueError:
        return None


def working_days(start: date = TODAY, days: int = 30) -> list[date]:
    """Робочі дні календаря: з наступного дня після TODAY, без субот і неділь."""
    return [d for d in (start + timedelta(n) for n in range(1, days + 1)) if d.weekday() < 5]


def canonical_body(body: dict) -> str:
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass
class Fault:
    kind: str                 # connect | unavailable | lost_response
    method: str               # GET | POST
    path_prefix: str          # напр. "/v1/slots" або "/v1/appointments"
    times: int = 1
    retry_after: int | None = None   # для unavailable: заголовок Retry-After, секунд


@dataclass
class ClinicBackend:
    """Стан «зовнішньої» системи: записи, ключі ідемпотентності, журнал запитів, заплановані збої."""

    appointments: dict[str, dict] = field(default_factory=dict)
    idempotency: dict[str, tuple[str, str]] = field(default_factory=dict)   # ключ → (відбиток тіла, номер)
    faults: list[Fault] = field(default_factory=list)
    journal: list[str] = field(default_factory=list)
    next_number: int = FIRST_NEW_ID

    def __post_init__(self):
        if not self.appointments:
            for number, owner, pet, service, sid, note in SEED:
                self.appointments[number] = self._record(number, owner, pet, service, sid, note)

    # --- керування імітацією -----------------------------------------------------------------

    def fail_next(self, kind: str, method: str = "GET", path_prefix: str = "/v1/", times: int = 1,
                  retry_after: int | None = None) -> None:
        """Наступні `times` запитів method із таким початком шляху завершаться збоєм kind."""
        if kind not in {"connect", "unavailable", "lost_response"}:
            raise ValueError(f"Невідомий вид збою: {kind}")
        self.faults.append(Fault(kind, method, path_prefix, times, retry_after))

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def count(self, owner_id: str | None = None, active: bool = True) -> int:
        return sum(1 for a in self.appointments.values()
                   if (owner_id is None or a["owner_id"] == owner_id) and (not active or a["status"] == "booked"))

    def rows(self, owner_id: str) -> list[dict]:
        return [a for a in self.appointments.values() if a["owner_id"] == owner_id]

    # --- обробка запитів ---------------------------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        taken = self._take_fault(request.method, path)
        fault = taken.kind if taken else None
        if fault == "connect":
            self.journal.append(f"{request.method} {path} → запит не дійшов (немає з'єднання)")
            raise httpx.ConnectError("Календар клініки недоступний", request=request)
        if fault == "unavailable":
            self.journal.append(f"{request.method} {path} → 503, запит не оброблено")
            headers = {"Retry-After": str(taken.retry_after)} if taken.retry_after is not None else {}
            return httpx.Response(503, json={"error": "unavailable"}, headers=headers)
        response = self._route(request, path)
        if fault == "lost_response":
            self.journal.append(f"{request.method} {path} → виконано ({response.status_code}), але відповідь загубилася")
            raise httpx.ReadTimeout("Відповідь календаря не надійшла", request=request)
        self.journal.append(f"{request.method} {path} → {response.status_code}")
        return response

    def _take_fault(self, method: str, path: str) -> Fault | None:
        for f in self.faults:
            if f.times > 0 and f.method == method and path.startswith(f.path_prefix):
                f.times -= 1
                return f
        return None

    def _route(self, request: httpx.Request, path: str) -> httpx.Response:
        parts = [p for p in path.split("/") if p][1:]          # без "v1"
        if request.method == "GET" and parts == ["slots"]:
            return self._slots(request.url.params.get("service_id", ""), request.url.params.get("day", ""))
        if request.method == "GET" and len(parts) == 2 and parts[0] == "appointments":
            a = self.appointments.get(parts[1])
            return httpx.Response(200, json=a) if a else httpx.Response(404, json={"error": "not_found"})
        if request.method == "POST" and parts == ["appointments"]:
            return self._create(json.loads(request.content or b"{}"), request.headers.get("Idempotency-Key"))
        if request.method == "POST" and len(parts) == 3 and parts[0] == "appointments" and parts[2] == "cancel":
            a = self.appointments.get(parts[1])
            if not a:
                return httpx.Response(404, json={"error": "not_found"})
            a["status"] = "cancelled"
            return httpx.Response(200, json=a)
        if request.method == "POST" and parts == ["admin", "cancel-all"]:
            for a in self.appointments.values():
                a["status"] = "cancelled"
            return httpx.Response(200, json={"cancelled": len(self.appointments)})
        return httpx.Response(404, json={"error": "no_such_endpoint"})

    def _taken(self) -> set[str]:
        return {a["slot_id"] for a in self.appointments.values() if a["status"] == "booked"}

    def _slots(self, service_id: str, day_text: str) -> httpx.Response:
        if service_id not in KNOWN_SERVICES:
            return httpx.Response(404, json={"error": "unknown_service"})
        if service_id not in BOOKABLE:
            return httpx.Response(422, json={"error": "not_bookable_online"})
        try:
            day = date.fromisoformat(day_text)
        except ValueError:
            return httpx.Response(422, json={"error": "invalid_day"})
        if day not in working_days():
            return httpx.Response(200, json={"slots": []})
        taken = self._taken()
        free = [{"slot_id": slot_id(day, t), "starts_at": f"{day.isoformat()}T{t[:2]}:{t[2:]}", "vet": VETS[t]}
                for t in TIMES if slot_id(day, t) not in taken]
        return httpx.Response(200, json={"slots": free})

    def _create(self, body: dict, key: str | None) -> httpx.Response:
        fingerprint = hashlib.sha256(canonical_body(body).encode("utf-8")).hexdigest()
        if key and key in self.idempotency:                      # повтор: той самий ключ
            stored_fp, number = self.idempotency[key]
            if stored_fp != fingerprint:
                return httpx.Response(422, json={"error": "idempotency_key_conflict"})
            return httpx.Response(200, json=self.appointments[number], headers={"Idempotent-Replayed": "true"})

        owner, pet, service = body.get("owner_id"), body.get("pet_id"), body.get("service_id")
        if owner not in OWNERS or pet not in OWNERS[owner]["pets"]:
            return httpx.Response(403, json={"error": "pet_not_owned"})
        if service not in BOOKABLE:
            return httpx.Response(422, json={"error": "not_bookable_online"})
        sid = body.get("slot_id")
        if sid is None and body.get("day"):                       # «перше вільне вікно дня»
            free = self._slots(service, body["day"]).json().get("slots", [])
            if not free:
                return httpx.Response(409, json={"error": "no_free_slots"})
            sid = free[0]["slot_id"]
        day = slot_day(sid or "")
        if day is None or day not in working_days() or sid[-4:] not in TIMES:
            return httpx.Response(404, json={"error": "unknown_slot"})
        if sid in self._taken():
            return httpx.Response(409, json={"error": "slot_taken"})

        number = f"AP-{self.next_number}"
        self.next_number += 1
        record = self._record(number, owner, pet, service, sid, body.get("note", ""))
        self.appointments[number] = record                       # запис і ключ — в одній «транзакції»
        if key:
            self.idempotency[key] = (fingerprint, number)
        return httpx.Response(201, json=record)

    @staticmethod
    def _record(number, owner, pet, service, sid, note) -> dict:
        day = slot_day(sid)
        return {"appointment_id": number, "owner_id": owner, "pet_id": pet, "pet": OWNERS[owner]["pets"][pet],
                "service_id": service, "slot_id": sid,
                "starts_at": f"{day.isoformat()}T{sid[-4:-2]}:{sid[-2:]}" if day else None,
                "note": note, "status": "booked"}
