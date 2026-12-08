"""Persistence for jobs, offers and mechanic presence.

Two implementations behind one protocol:

* ``InMemoryStore`` - deterministic, used by the test-suite and local dev.
* ``DynamoDBStore``  - production. Every state change is a conditional write,
  which is what makes "exactly one mechanic wins" true without a Redis lock.

Neither implementation contains business logic; ordering lives in ``cascade``.
"""
from __future__ import annotations

import math
from typing import Any, Protocol

from app.dispatch.types import ACTIVE_JOB_STATUSES, OFFER_PENDING

try:  # boto3 is optional for local/test runs
    import boto3
    from botocore.exceptions import ClientError
except ImportError:  # pragma: no cover - exercised only without boto3
    boto3 = None
    ClientError = Exception  # type: ignore[assignment]


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in km. Good enough for a same-city radius filter."""
    radius = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * radius * math.asin(math.sqrt(a)), 3)


class DispatchStore(Protocol):
    # -- jobs ---------------------------------------------------------------
    def create_job(self, job: dict[str, Any]) -> None: ...

    def get_job(self, job_id: str) -> dict[str, Any] | None: ...

    def transition_job(
        self, job_id: str, expected: dict[str, Any], fields: dict[str, Any]
    ) -> bool: ...

    def claim_job(
        self, job_id: str, mechanic_id: str, offer_id: str, now: int
    ) -> bool: ...

    # -- offers -------------------------------------------------------------
    def create_offer_if_absent(self, offer: dict[str, Any]) -> bool: ...

    def get_offer(self, offer_id: str) -> dict[str, Any] | None: ...

    def settle_offer(
        self,
        offer_id: str,
        expected_status: str,
        new_status: str,
        now: int,
        require_unexpired: bool = False,
    ) -> bool: ...

    def list_mechanic_offers(self, mechanic_id: str) -> list[dict[str, Any]]: ...

    # -- mechanics ----------------------------------------------------------
    def upsert_mechanic(self, mechanic: dict[str, Any]) -> None: ...

    def get_mechanic(self, mechanic_id: str) -> dict[str, Any] | None: ...

    def find_mechanics(
        self, skill: str, lat: float, lng: float, limit: int
    ) -> list[dict[str, Any]]: ...


class InMemoryStore:
    """Thread-unsafe on purpose: the test client is single-threaded."""

    def __init__(self) -> None:
        self.jobs: dict[str, dict[str, Any]] = {}
        self.offers: dict[str, dict[str, Any]] = {}
        self.mechanics: dict[str, dict[str, Any]] = {}

    def create_job(self, job: dict[str, Any]) -> None:
        self.jobs[job["job_id"]] = dict(job)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        job = self.jobs.get(job_id)
        return dict(job) if job else None

    def transition_job(
        self, job_id: str, expected: dict[str, Any], fields: dict[str, Any]
    ) -> bool:
        job = self.jobs.get(job_id)
        if job is None:
            return False
        for key, wanted in expected.items():
            if wanted is None:
                if job.get(key) is not None:
                    return False
            elif job.get(key) != wanted:
                return False
        job.update(fields)
        return True

    def claim_job(
        self, job_id: str, mechanic_id: str, offer_id: str, now: int
    ) -> bool:
        job = self.jobs.get(job_id)
        if job is None:
            return False
        if job.get("accepted_by"):
            return False
        if job.get("status") not in ACTIVE_JOB_STATUSES:
            return False
        job.update(
            status="ACCEPTED",
            accepted_by=mechanic_id,
            current_offer_id=offer_id,
            updated_at=now,
        )
        return True

    def create_offer_if_absent(self, offer: dict[str, Any]) -> bool:
        if offer["offer_id"] in self.offers:
            return False
        self.offers[offer["offer_id"]] = dict(offer)
        return True

    def get_offer(self, offer_id: str) -> dict[str, Any] | None:
        offer = self.offers.get(offer_id)
        return dict(offer) if offer else None

    def settle_offer(
        self,
        offer_id: str,
        expected_status: str,
        new_status: str,
        now: int,
        require_unexpired: bool = False,
    ) -> bool:
        offer = self.offers.get(offer_id)
        if offer is None or offer.get("status") != expected_status:
            return False
        if require_unexpired and int(offer.get("expires_at", 0)) <= now:
            return False
        offer["status"] = new_status
        offer["settled_at"] = now
        return True

    def list_mechanic_offers(self, mechanic_id: str) -> list[dict[str, Any]]:
        rows = [
            dict(o)
            for o in self.offers.values()
            if o.get("mechanic_id") == mechanic_id
        ]
        return sorted(rows, key=lambda o: int(o.get("created_at", 0)), reverse=True)

    def upsert_mechanic(self, mechanic: dict[str, Any]) -> None:
        self.mechanics[mechanic["mechanic_id"]] = dict(mechanic)

    def get_mechanic(self, mechanic_id: str) -> dict[str, Any] | None:
        mechanic = self.mechanics.get(mechanic_id)
        return dict(mechanic) if mechanic else None

    def find_mechanics(
        self, skill: str, lat: float, lng: float, limit: int
    ) -> list[dict[str, Any]]:
        matches = [
            dict(m)
            for m in self.mechanics.values()
            if m.get("online") and m.get("skill") == skill
        ]
        for m in matches:
            m["distance_km"] = haversine_km(lat, lng, float(m["lat"]), float(m["lng"]))
        matches.sort(key=lambda m: (m["distance_km"], -float(m.get("rating", 0))))
        return matches[:limit]


class DynamoDBStore:
    """Conditional-write persistence. See ``infra/`` for the table definitions."""

    def __init__(
        self,
        jobs_table: str,
        offers_table: str,
        mechanics_table: str,
        region: str | None = None,
        client=None,
    ) -> None:
        if client is None:
            if boto3 is None:  # pragma: no cover
                raise RuntimeError("boto3 is required for DISPATCH_BACKEND=dynamodb")
            client = boto3.client("dynamodb", region_name=region)
        self._ddb = client
        self.jobs_table = jobs_table
        self.offers_table = offers_table
        self.mechanics_table = mechanics_table
        # The low-level client speaks AttributeValue dicts; the resource layer
        # would hide the condition expressions we deliberately need.
        from boto3.dynamodb.types import TypeDeserializer, TypeSerializer

        self._type_serializer = TypeSerializer()
        self._type_deserializer = TypeDeserializer()

    # -- (de)serialisation --------------------------------------------------
    @staticmethod
    def _coerce(value: Any) -> Any:
        """boto3 refuses Python floats; DynamoDB numbers are Decimal."""
        from decimal import Decimal

        if isinstance(value, float):
            return Decimal(str(value))
        if isinstance(value, list):
            return [DynamoDBStore._coerce(item) for item in value]
        if isinstance(value, dict):
            return {key: DynamoDBStore._coerce(item) for key, item in value.items()}
        return value

    def _serialize(self, value: Any) -> dict[str, Any]:
        return self._type_serializer.serialize(self._coerce(value))

    def _to_item(self, item: dict[str, Any]) -> dict[str, Any]:
        return {key: self._serialize(value) for key, value in item.items()}

    def _from_item(self, item: dict[str, Any]) -> dict[str, Any]:
        return {key: self._type_deserializer.deserialize(value) for key, value in item.items()}

    # -- helpers ------------------------------------------------------------
    @staticmethod
    def _plain(item: dict[str, Any] | None) -> dict[str, Any] | None:
        if item is None:
            return None
        from decimal import Decimal

        def unwrap(value: Any) -> Any:
            if isinstance(value, Decimal):
                return int(value) if value == value.to_integral_value() else float(value)
            if isinstance(value, list):
                return [unwrap(v) for v in value]
            if isinstance(value, dict):
                return {k: unwrap(v) for k, v in value.items()}
            return value

        return {k: unwrap(v) for k, v in item.items()}


    @staticmethod
    def _expr(fields: dict[str, Any]):
        names: dict[str, str] = {}
        values: dict[str, Any] = {}
        parts: list[str] = []
        for index, (key, value) in enumerate(fields.items()):
            names[f"#f{index}"] = key
            values[f":v{index}"] = value
            parts.append(f"#f{index} = :v{index}")
        return ", ".join(parts), names, values

    @staticmethod
    def _condition(expected: dict[str, Any]):
        names: dict[str, str] = {}
        values: dict[str, Any] = {}
        parts: list[str] = []
        for index, (key, value) in enumerate(expected.items()):
            names[f"#c{index}"] = key
            if value is None:
                parts.append(f"attribute_not_exists(#c{index})")
            else:
                values[f":c{index}"] = value
                parts.append(f"#c{index} = :c{index}")
        return " AND ".join(parts), names, values

    def _conditional_update(
        self, table: str, key: dict[str, Any], expected: dict[str, Any], fields: dict[str, Any]
    ) -> bool:
        set_clause, names, values = self._expr(fields)
        condition, c_names, c_values = self._condition(expected)
        names.update(c_names)
        values.update(c_values)
        values = {key: self._serialize(value) for key, value in values.items()}
        try:
            self._ddb.update_item(
                TableName=table,
                Key=key,
                UpdateExpression=f"SET {set_clause}",
                ConditionExpression=condition,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
            )
            return True
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    # -- jobs ---------------------------------------------------------------
    def create_job(self, job: dict[str, Any]) -> None:
        self._ddb.put_item(TableName=self.jobs_table, Item=self._to_item(job))

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        response = self._ddb.get_item(
            TableName=self.jobs_table, Key={"job_id": self._serialize(job_id)}
        )
        item = response.get("Item")
        return self._plain(self._from_item(item)) if item else None

    def transition_job(
        self, job_id: str, expected: dict[str, Any], fields: dict[str, Any]
    ) -> bool:
        return self._conditional_update(
            self.jobs_table, {"job_id": self._serialize(job_id)}, expected, fields
        )

    def claim_job(
        self, job_id: str, mechanic_id: str, offer_id: str, now: int
    ) -> bool:
        # `status IN (...)` cannot be expressed by the generic helper, so this
        # single write is hand-written.
        try:
            self._ddb.update_item(
                TableName=self.jobs_table,
                Key={"job_id": self._serialize(job_id)},
                UpdateExpression=(
                    "SET #status = :accepted, accepted_by = :mechanic, "
                    "current_offer_id = :offer, updated_at = :now"
                ),
                ConditionExpression=(
                    "attribute_not_exists(accepted_by) AND #status IN (:searching, :offered)"
                ),
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={
                    ":accepted": self._serialize("ACCEPTED"),
                    ":mechanic": self._serialize(mechanic_id),
                    ":offer": self._serialize(offer_id),
                    ":now": self._serialize(now),
                    ":searching": self._serialize("SEARCHING"),
                    ":offered": self._serialize("OFFERED"),
                },
            )
            return True
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    # -- offers -------------------------------------------------------------
    def create_offer_if_absent(self, offer: dict[str, Any]) -> bool:
        try:
            self._ddb.put_item(
                TableName=self.offers_table,
                Item=self._to_item(offer),
                ConditionExpression="attribute_not_exists(offer_id)",
            )
            return True
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def get_offer(self, offer_id: str) -> dict[str, Any] | None:
        response = self._ddb.get_item(
            TableName=self.offers_table, Key={"offer_id": self._serialize(offer_id)}
        )
        item = response.get("Item")
        return self._plain(self._from_item(item)) if item else None

    def settle_offer(
        self,
        offer_id: str,
        expected_status: str,
        new_status: str,
        now: int,
        require_unexpired: bool = False,
    ) -> bool:
        names = {"#status": "status"}
        values: dict[str, Any] = {
            ":expected": expected_status,
            ":new": new_status,
            ":now": now,
        }
        condition = "#status = :expected"
        if require_unexpired:
            condition += " AND expires_at > :now"
        try:
            self._ddb.update_item(
                TableName=self.offers_table,
                Key={"offer_id": self._serialize(offer_id)},
                UpdateExpression="SET #status = :new, settled_at = :now",
                ConditionExpression=condition,
                ExpressionAttributeNames=names,
                ExpressionAttributeValues={
                    key: self._serialize(value) for key, value in values.items()
                },
            )
            return True
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def list_mechanic_offers(self, mechanic_id: str) -> list[dict[str, Any]]:
        response = self._ddb.query(
            TableName=self.offers_table,
            IndexName="mechanic_id-created_at",
            KeyConditionExpression="mechanic_id = :m",
            ExpressionAttributeValues={":m": self._serialize(mechanic_id)},
            ScanIndexForward=False,
            Limit=50,
        )
        return [self._plain(self._from_item(item)) or {} for item in response.get("Items", [])]

    # -- mechanics ----------------------------------------------------------
    def upsert_mechanic(self, mechanic: dict[str, Any]) -> None:
        self._ddb.put_item(TableName=self.mechanics_table, Item=self._to_item(mechanic))

    def get_mechanic(self, mechanic_id: str) -> dict[str, Any] | None:
        response = self._ddb.get_item(
            TableName=self.mechanics_table, Key={"mechanic_id": self._serialize(mechanic_id)}
        )
        item = response.get("Item")
        return self._plain(self._from_item(item)) if item else None

    def find_mechanics(
        self, skill: str, lat: float, lng: float, limit: int
    ) -> list[dict[str, Any]]:
        # MVP: filtered scan. A fleet of a few hundred mechanics is tiny; the
        # PostGIS/geo-index upgrade is tracked as a follow-up, not hidden here.
        response = self._ddb.scan(
            TableName=self.mechanics_table,
            FilterExpression="skill = :skill AND #online = :true",
            ExpressionAttributeNames={"#online": "online"},
            ExpressionAttributeValues={
                ":skill": self._serialize(skill),
                ":true": self._serialize(True),
            },
        )
        matches = [
            self._plain(self._from_item(item)) or {}
            for item in response.get("Items", [])
        ]
        for mechanic in matches:
            mechanic["distance_km"] = haversine_km(
                lat, lng, float(mechanic["lat"]), float(mechanic["lng"])
            )
        matches.sort(key=lambda m: (m["distance_km"], -float(m.get("rating", 0))))
        return matches[:limit]


_STORE: DispatchStore | None = None


def create_store(backend: str | None = None) -> DispatchStore:
    """Return the process-wide store for the configured backend."""
    from app.config import settings

    global _STORE
    if _STORE is not None:
        return _STORE

    backend = (backend or settings.DISPATCH_BACKEND).lower()
    if backend == "dynamodb":
        _STORE = DynamoDBStore(
            jobs_table=settings.JOBS_TABLE,
            offers_table=settings.OFFERS_TABLE,
            mechanics_table=settings.MECHANICS_TABLE,
            region=settings.AWS_REGION,
        )
    else:
        _STORE = InMemoryStore()
    return _STORE


def reset_store() -> None:
    """Test hook: drop the cached store between cases."""
    global _STORE
    _STORE = None
