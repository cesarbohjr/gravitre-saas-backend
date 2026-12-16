"""Autonomous run budgets — daily caps on actions, tokens, and spend (STA-109)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from math import isfinite
from typing import Any, Literal

from app.workflows.audit import write_audit_event
from app.core.safe_dict import safe_normalize_stored_dict

BudgetDimension = Literal["actions", "tokens", "spend_usd"]

AUDIT_BUDGET_BLOCKED = "operator.auto_execute.budget_blocked"

# Rough USD estimate when only credits are known (matches enterprise cost views).
ESTIMATED_USD_PER_CREDIT = 0.01


class AutonomousBudgetExceededError(Exception):
    """Raised when an autonomous run would exceed a configured daily cap."""

    code = "AUTONOMOUS_BUDGET_EXCEEDED"

    def __init__(
        self,
        *,
        dimension: BudgetDimension,
        limit: float,
        used: float,
        operator_id: str,
    ) -> None:
        self.dimension = dimension
        self.limit = limit
        self.used = used
        self.operator_id = operator_id
        super().__init__(
            f"Autonomous run budget exceeded for operator {operator_id}: "
            f"{dimension} daily limit {limit}, current usage {used}"
        )


class AutonomousBudgetUnavailableError(RuntimeError):
    """An unreadable, invalid or contended budget must never grant execution."""

    code = "AUTONOMOUS_BUDGET_UNAVAILABLE"


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


def _org_settings(client: Any, org_id: str) -> dict[str, Any]:
    row = (
        client.table("organizations")
        .select("settings")
        .eq("id", org_id)
        .limit(1)
        .execute()
        .data
    )
    if not row:
        raise AutonomousBudgetUnavailableError("Organization budget settings are unavailable")
    settings = row[0].get("settings")
    if settings is not None and not isinstance(settings, dict):
        raise AutonomousBudgetUnavailableError("Invalid organization budget settings")
    return settings or {}


def get_org_autonomous_budget_defaults(client: Any, org_id: str) -> dict[str, float | None]:
    enterprise = _org_settings(client, org_id).get("enterprise")
    if enterprise is not None and not isinstance(enterprise, dict):
        raise AutonomousBudgetUnavailableError("Invalid enterprise budget settings")
    if enterprise is None:
        enterprise = {}
    raw = enterprise.get("autonomousRunBudgets")
    if raw is not None and not isinstance(raw, dict):
        raise AutonomousBudgetUnavailableError("Invalid autonomous budget defaults")
    if raw is None:
        raw = {}
    return {
        "maxActionsPerDay": _optional_int(raw.get("maxActionsPerDay")),
        "maxTokensPerDay": _optional_int(raw.get("maxTokensPerDay")),
        "maxSpendUsdPerDay": _optional_float(raw.get("maxSpendUsdPerDay")),
    }


def _optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        if isinstance(value, bool):
            raise ValueError
        parsed = Decimal(str(value))
        if not parsed.is_finite() or parsed < 0 or parsed != parsed.to_integral_value() or parsed > 2147483647:
            raise ValueError
        return int(parsed)
    except (TypeError, ValueError, InvalidOperation, OverflowError) as exc:
        raise AutonomousBudgetUnavailableError("Invalid integer budget limit") from exc


def _optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        if isinstance(value, bool):
            raise ValueError
        parsed = float(value)
        if not isfinite(parsed) or parsed < 0:
            raise ValueError
        return parsed
    except (TypeError, ValueError, OverflowError) as exc:
        raise AutonomousBudgetUnavailableError("Invalid spend budget limit") from exc


def get_effective_budgets(client: Any, org_id: str, operator: dict[str, Any]) -> dict[str, int | float | None]:
    org_defaults = get_org_autonomous_budget_defaults(client, org_id)
    return {
        "maxActionsPerDay": _optional_int(operator.get("auto_run_max_actions_per_day"))
        if operator.get("auto_run_max_actions_per_day") is not None
        else org_defaults["maxActionsPerDay"],
        "maxTokensPerDay": _optional_int(operator.get("auto_run_max_tokens_per_day"))
        if operator.get("auto_run_max_tokens_per_day") is not None
        else org_defaults["maxTokensPerDay"],
        "maxSpendUsdPerDay": _optional_float(operator.get("auto_run_max_spend_usd_per_day"))
        if operator.get("auto_run_max_spend_usd_per_day") is not None
        else org_defaults["maxSpendUsdPerDay"],
    }


def get_daily_usage(
    client: Any,
    org_id: str,
    operator_id: str,
    *,
    usage_date: date | None = None,
) -> dict[str, float]:
    day = usage_date or _utc_today()
    rows = (
        client.table("operator_autonomous_usage_daily")
        .select("action_count, token_count, spend_usd")
        .eq("org_id", org_id)
        .eq("operator_id", operator_id)
        .eq("usage_date", day.isoformat())
        .limit(1)
        .execute()
        .data
        or []
    )
    if not rows:
        return {"actions": 0.0, "tokens": 0.0, "spendUsd": 0.0}
    row = rows[0]
    return {
        "actions": float(row.get("action_count") or 0),
        "tokens": float(row.get("token_count") or 0),
        "spendUsd": round(float(row.get("spend_usd") or 0), 4),
    }


def _would_exceed(limit: int | float | None, used: float, projected: float) -> bool:
    if limit is None:
        return False
    return Decimal(str(used)) + Decimal(str(projected)) > Decimal(str(limit))


def check_autonomous_budget(
    client: Any,
    org_id: str,
    operator: dict[str, Any],
    *,
    projected_actions: int = 0,
    projected_tokens: int = 0,
    projected_spend_usd: float = 0.0,
) -> None:
    """Raise AutonomousBudgetExceededError when a projected increment exceeds caps."""
    operator_id = str(operator["id"])
    budgets = get_effective_budgets(client, org_id, operator)
    usage = get_daily_usage(client, org_id, operator_id)

    if _would_exceed(budgets["maxActionsPerDay"], usage["actions"], projected_actions):
        raise AutonomousBudgetExceededError(
            dimension="actions",
            limit=float(budgets["maxActionsPerDay"] or 0),
            used=usage["actions"],
            operator_id=operator_id,
        )
    if _would_exceed(budgets["maxTokensPerDay"], usage["tokens"], projected_tokens):
        raise AutonomousBudgetExceededError(
            dimension="tokens",
            limit=float(budgets["maxTokensPerDay"] or 0),
            used=usage["tokens"],
            operator_id=operator_id,
        )
    if _would_exceed(budgets["maxSpendUsdPerDay"], usage["spendUsd"], projected_spend_usd):
        raise AutonomousBudgetExceededError(
            dimension="spend_usd",
            limit=float(budgets["maxSpendUsdPerDay"] or 0),
            used=usage["spendUsd"],
            operator_id=operator_id,
        )


_USAGE_TABLE = "operator_autonomous_usage_daily"
_MAX_CAS_ATTEMPTS = 12
_CURRENCY_QUANTUM = Decimal("0.0001")


def _spend_units(value: Any) -> Decimal:
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0:
            raise ValueError
        return amount.quantize(_CURRENCY_QUANTUM, rounding=ROUND_CEILING)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise AutonomousBudgetUnavailableError("Invalid spend usage") from exc


def _increments(actions: Any, tokens: Any, spend_usd: Any) -> tuple[int, int, Decimal]:
    a = _optional_int(actions)
    t = _optional_int(tokens)
    if a is None or t is None:
        raise AutonomousBudgetUnavailableError("Missing usage increment")
    return a, t, _spend_units(spend_usd)


def _resource_pool_configured(client: Any, org_id: str) -> bool:
    settings = _org_settings(client, org_id)
    enterprise = settings.get("enterprise")
    if enterprise is None:
        return False
    if not isinstance(enterprise, dict):
        raise AutonomousBudgetUnavailableError("Invalid enterprise budget settings")
    pool = enterprise.get("autonomousResourcePool")
    if pool is None:
        return False
    if not isinstance(pool, dict):
        raise AutonomousBudgetUnavailableError("Invalid organization resource pool")
    for key in ("maxActionsPerDay", "maxTokensPerDay", "maxSpendUsdPerDay"):
        value = pool.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise AutonomousBudgetUnavailableError("Invalid organization resource pool limit")
        (_optional_float if key == "maxSpendUsdPerDay" else _optional_int)(value)
    return True


def _pool_charge(client: Any, org_id: str, operator_id: str, *, actions: int, tokens: int,
                 spend: Decimal, usage_date: date, enforce: bool) -> None:
    """A configured pool requires one transactional debit; never fall back to CAS."""
    try:
        response = client.rpc("record_enterprise_autonomous_usage", {
            "p_org": org_id, "p_operator": operator_id, "p_day": usage_date.isoformat(),
            "p_actions": actions, "p_tokens": tokens, "p_spend": float(spend), "p_enforce": enforce,
        }).execute().data
    except Exception as exc:
        raise AutonomousBudgetUnavailableError("Enterprise resource pool debit was not acknowledged") from exc
    if not isinstance(response, dict):
        raise AutonomousBudgetUnavailableError("Invalid enterprise resource pool receipt")
    if response.get("status") == "blocked" and enforce:
        dimension = response.get("dimension")
        if dimension not in {"actions", "tokens", "spend_usd"}:
            raise AutonomousBudgetUnavailableError("Invalid enterprise budget denial")
        limit, used = _optional_float(response.get("limit")), _optional_float(response.get("used"))
        if limit is None or used is None:
            raise AutonomousBudgetUnavailableError("Incomplete enterprise budget denial")
        raise AutonomousBudgetExceededError(dimension=dimension, limit=limit, used=used, operator_id=operator_id)
    if response.get("status") != "reserved" or any(str(response.get(key)) != value for key, value in (
        ("org_id", org_id), ("operator_id", operator_id), ("usage_date", usage_date.isoformat()),
    )):
        raise AutonomousBudgetUnavailableError("Enterprise resource pool receipt scope mismatch")


def _charge_usage(client: Any, org_id: str, operator_id: str, *, actions: int,
                  tokens: int, spend_usd: float, usage_date: date, enforce: bool) -> None:
    """Atomically claim quota using the existing tenant/day unique row.

    A duplicate initial insert or a lost compare-and-set is retried; an
    ambiguous transport response is never retried because it may have charged
    quota. No process-local lock or last-writer-wins upsert is authoritative.
    """
    da, dt, ds = _increments(actions, tokens, spend_usd)
    if not (da or dt or ds):
        return
    if _resource_pool_configured(client, org_id):
        _pool_charge(client, org_id, operator_id, actions=da, tokens=dt, spend=ds, usage_date=usage_date, enforce=enforce)
        return
    scope = {"org_id": org_id, "operator_id": operator_id, "usage_date": usage_date.isoformat()}

    def scoped(query):
        for field, value in scope.items():
            query = query.eq(field, value)
        return query

    for _ in range(_MAX_CAS_ATTEMPTS):
        rows = scoped(client.table(_USAGE_TABLE).select("*")).limit(2).execute().data
        if not isinstance(rows, list) or len(rows) > 1:
            raise AutonomousBudgetUnavailableError("Invalid budget ledger response")
        old = rows[0] if rows else None
        if old is not None and (
            any(str(old.get(k)) != str(v) for k, v in scope.items()) or not old.get("id")
        ):
            raise AutonomousBudgetUnavailableError("Budget ledger scope mismatch")
        a, t, spend = _increments(old["action_count"], old["token_count"], old["spend_usd"]) if old else (0, 0, Decimal(0))
        if enforce:
            # Re-read current operator policy on every contested attempt.
            operator = load_budget_operator(client, org_id, operator_id)
            if not is_autonomous_operator(operator):
                raise AutonomousBudgetUnavailableError("Autonomous operator is not enabled")
            limits = get_effective_budgets(client, org_id, operator)
            for dimension, limit, used, delta in (
                ("actions", limits["maxActionsPerDay"], a, da),
                ("tokens", limits["maxTokensPerDay"], t, dt),
                ("spend_usd", limits["maxSpendUsdPerDay"], spend, ds),
            ):
                if _would_exceed(limit, used, delta):
                    raise AutonomousBudgetExceededError(dimension=dimension, limit=float(limit),
                                                        used=float(used), operator_id=operator_id)
        payload = {"action_count": a + da, "token_count": t + dt, "spend_usd": float(spend + ds),
                   "updated_at": datetime.now(timezone.utc).isoformat()}
        if old is None:
            try:
                written = client.table(_USAGE_TABLE).insert({**scope, **payload}).execute().data
            except Exception as exc:
                if (getattr(exc, "code", None) or getattr(exc, "sqlstate", None)) == "23505":
                    continue
                raise
        else:
            # Values, rather than a wall-clock timestamp, fence concurrent increments.
            written = (scoped(client.table(_USAGE_TABLE).update(payload)).eq("id", old["id"])
                       .eq("action_count", old["action_count"]).eq("token_count", old["token_count"])
                       .eq("spend_usd", old["spend_usd"]).execute().data)
            if written == []:
                continue  # acknowledged no-op, another writer won
        if (not isinstance(written, list) or len(written) != 1
                or any(str(written[0].get(k)) != str(v) for k, v in scope.items())
                or not written[0].get("id") or (old and written[0]["id"] != old["id"])
                or _increments(written[0].get("action_count"), written[0].get("token_count"),
                               written[0].get("spend_usd")) != (a + da, t + dt, spend + ds)):
            raise AutonomousBudgetUnavailableError("Budget debit was not acknowledged")
        return
    raise AutonomousBudgetUnavailableError("Budget ledger is busy; execution deferred")


def load_budget_operator(client: Any, org_id: str, operator_id: str) -> dict[str, Any]:
    rows = (client.table("operators").select("*").eq("org_id", org_id).eq("id", operator_id)
            .limit(2).execute().data or [])
    if (len(rows) != 1 or str(rows[0].get("org_id")) != org_id
            or str(rows[0].get("id")) != operator_id or rows[0].get("deleted_at")
            or rows[0].get("status") != "active"):
        raise AutonomousBudgetUnavailableError("Operator budget authority is unavailable")
    return rows[0]


def reserve_autonomous_usage(client: Any, org_id: str, operator_id: str, *,
                             actions: int = 0, tokens: int = 0, spend_usd: float = 0.0) -> date:
    day = _utc_today()
    try:
        _charge_usage(client, org_id, operator_id, actions=actions, tokens=tokens, spend_usd=spend_usd,
                      usage_date=day, enforce=True)
        return day
    except (AutonomousBudgetExceededError, AutonomousBudgetUnavailableError):
        raise
    except Exception as exc:
        raise AutonomousBudgetUnavailableError("Budget reservation could not be established") from exc


def record_autonomous_usage(
    client: Any, org_id: str, operator_id: str, *, actions: int = 0, tokens: int = 0,
    spend_usd: float = 0.0, usage_date: date | None = None,
) -> None:
    """Atomically account for already incurred usage; never erase concurrent debits."""
    _charge_usage(client, org_id, operator_id, actions=actions, tokens=tokens, spend_usd=spend_usd,
                  usage_date=usage_date or _utc_today(), enforce=False)


def enforce_autonomous_tool_budget(
    client: Any,
    org_id: str,
    operator_id: str,
    *,
    actor_id: str | None = None,
    require_autonomous: bool = False,
) -> None:
    """Reserve one action atomically before tool invocation."""
    try:
        op = load_budget_operator(client, org_id, operator_id)
        if not is_autonomous_operator(op):
            if require_autonomous:
                raise AutonomousBudgetUnavailableError("Autonomous execution was disabled")
            return
        reserve_autonomous_usage(client, org_id, operator_id, actions=1)
    except AutonomousBudgetExceededError as exc:
        write_audit_event(
            client,
            org_id=org_id,
            actor_id=actor_id,
            action=AUDIT_BUDGET_BLOCKED,
            resource_type="operator",
            resource_id=operator_id,
            metadata={
                "dimension": exc.dimension,
                "limit": exc.limit,
                "used": exc.used,
                "source": "tool_invoke",
            },
        )
        raise


def update_operator_run_budgets(
    client: Any,
    *,
    org_id: str,
    operator_id: str,
    max_actions_per_day: int | None = None,
    max_tokens_per_day: int | None = None,
    max_spend_usd_per_day: float | None = None,
    actor_id: str,
    unset: set[str] | None = None,
) -> dict[str, Any]:
    unset = unset or set()
    payload: dict[str, Any] = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if "maxActionsPerDay" in unset:
        payload["auto_run_max_actions_per_day"] = None
    elif max_actions_per_day is not None:
        payload["auto_run_max_actions_per_day"] = max_actions_per_day
    if "maxTokensPerDay" in unset:
        payload["auto_run_max_tokens_per_day"] = None
    elif max_tokens_per_day is not None:
        payload["auto_run_max_tokens_per_day"] = max_tokens_per_day
    if "maxSpendUsdPerDay" in unset:
        payload["auto_run_max_spend_usd_per_day"] = None
    elif max_spend_usd_per_day is not None:
        payload["auto_run_max_spend_usd_per_day"] = round(float(max_spend_usd_per_day), 4)

    updated = (
        client.table("operators")
        .update(payload)
        .eq("org_id", org_id)
        .eq("id", operator_id)
        .execute()
    )
    if not updated.data:
        raise ValueError("Operator not found")
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=actor_id,
        action="operator.auto_execute.budgets_updated",
        resource_type="operator",
        resource_id=operator_id,
        metadata={
            "maxActionsPerDay": updated.data[0].get("auto_run_max_actions_per_day"),
            "maxTokensPerDay": updated.data[0].get("auto_run_max_tokens_per_day"),
            "maxSpendUsdPerDay": updated.data[0].get("auto_run_max_spend_usd_per_day"),
        },
    )
    return dict(updated.data[0])


def build_budget_status(client: Any, org_id: str, operator: dict[str, Any]) -> dict[str, Any]:
    operator_id = str(operator["id"])
    limits = get_effective_budgets(client, org_id, operator)
    usage = get_daily_usage(client, org_id, operator_id)
    return {
        "limits": limits,
        "usageToday": usage,
        "usageDate": _utc_today().isoformat(),
    }


def credits_to_estimated_usd(credits: int) -> float:
    return round(max(int(credits or 0), 0) * ESTIMATED_USD_PER_CREDIT, 4)


def is_autonomous_operator(operator: dict[str, Any]) -> bool:
    from app.operators.services.auto_execute_service import get_execution_mode

    return get_execution_mode(operator) != "plan_only"


def record_autonomous_llm_usage(
    client: Any,
    org_id: str,
    operator_id: str,
    *,
    input_tokens: int,
    output_tokens: int,
    spend_usd: float,
) -> None:
    tokens = max(int(input_tokens or 0), 0) + max(int(output_tokens or 0), 0)
    record_autonomous_usage(
        client,
        org_id,
        operator_id,
        tokens=tokens,
        spend_usd=float(spend_usd or 0),
    )


def check_autonomous_llm_budget(
    client: Any,
    org_id: str,
    operator: dict[str, Any],
    *,
    projected_tokens: int,
    projected_spend_usd: float,
) -> None:
    check_autonomous_budget(
        client,
        org_id,
        operator,
        projected_tokens=projected_tokens,
        projected_spend_usd=projected_spend_usd,
    )


def update_org_autonomous_budget_defaults(
    client: Any,
    *,
    org_id: str,
    max_actions_per_day: int | None = None,
    max_tokens_per_day: int | None = None,
    max_spend_usd_per_day: float | None = None,
    actor_id: str,
    unset: set[str] | None = None,
) -> dict[str, float | int | None]:
    unset = unset or set()
    settings = _org_settings(client, org_id)
    enterprise = safe_normalize_stored_dict(settings, key="enterprise")
    budgets = safe_normalize_stored_dict(enterprise, key="autonomousRunBudgets")

    if "maxActionsPerDay" in unset:
        budgets.pop("maxActionsPerDay", None)
    elif max_actions_per_day is not None:
        budgets["maxActionsPerDay"] = max_actions_per_day
    if "maxTokensPerDay" in unset:
        budgets.pop("maxTokensPerDay", None)
    elif max_tokens_per_day is not None:
        budgets["maxTokensPerDay"] = max_tokens_per_day
    if "maxSpendUsdPerDay" in unset:
        budgets.pop("maxSpendUsdPerDay", None)
    elif max_spend_usd_per_day is not None:
        budgets["maxSpendUsdPerDay"] = round(float(max_spend_usd_per_day), 4)

    enterprise["autonomousRunBudgets"] = budgets
    settings["enterprise"] = enterprise
    client.table("organizations").update({"settings": settings}).eq("id", org_id).execute()
    write_audit_event(
        client,
        org_id=org_id,
        actor_id=actor_id,
        action="enterprise.autonomous_run_budgets.updated",
        resource_type="organization",
        resource_id=org_id,
        metadata={"autonomousRunBudgets": budgets},
    )
    return get_org_autonomous_budget_defaults(client, org_id)


def list_operator_budget_statuses(client: Any, org_id: str) -> list[dict[str, Any]]:
    from app.operators.repository import list_operators

    rows: list[dict[str, Any]] = []
    for operator in list_operators(client, org_id):
        status = build_budget_status(client, org_id, operator)
        rows.append(
            {
                "agentId": str(operator["id"]),
                "name": operator.get("name") or "",
                "executionMode": operator.get("execution_mode") or "plan_only",
                **status,
            }
        )
    return rows
