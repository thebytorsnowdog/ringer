"""Planned GLM/DeepSeek delegation. No network, no credential reads.

A budget cap is not this approval. Quota and provider errors do not reach
this selector. The recorded approval is the 2026-11-08 chat text.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP, ROUND_UP
from pathlib import Path
from typing import Any

MATRIX_PATH = Path(__file__).resolve().parent / "registry" / "delegation-matrix.json"
CATALOGUE_PATH = Path(__file__).resolve().parent / "registry" / "openrouter-catalogue-2026-11-08.json"
ECB_EXR_URL = (
    "https://data-api.ecb.europa.eu/service/data/EXR/D.GBP+USD.EUR.SP00.A"
    "?lastNObservations=1&format=csvdata"
)


def usd_gbp_from_eur_cross(eur_gbp: str, eur_usd: str) -> str:
    """GBP per 1 USD from the two euro crosses, half-up to five decimal places."""
    rate = (Decimal(eur_gbp) / Decimal(eur_usd)).quantize(Decimal("0.00001"), rounding=ROUND_HALF_UP)
    if rate <= 0:
        raise ValueError("fx rate must be positive")
    return format(rate, "f")


def fx_from_ecb_csv(text: str, *, fetched_on: str) -> dict[str, str]:
    """Read one ECB EXR csvdata table. Observation date is fx.dated, not the fetch date."""
    import csv

    rows = list(csv.reader(text.splitlines()))
    header = next((row for row in rows if "OBS_VALUE" in row and "TIME_PERIOD" in row), None)
    if header is None:
        raise ValueError("ECB CSV has no TIME_PERIOD and OBS_VALUE columns")
    key_at = header.index("KEY") if "KEY" in header else 0
    period_at = header.index("TIME_PERIOD")
    value_at = header.index("OBS_VALUE")
    found: dict[str, tuple[str, str]] = {}
    for row in rows:
        if len(row) <= max(key_at, period_at, value_at) or row == header:
            continue
        key = row[key_at]
        series = "GBP" if ".GBP." in key else "USD" if ".USD." in key else ""
        if series:
            found[series] = (row[period_at], row[value_at])
    if set(found) != {"GBP", "USD"}:
        raise ValueError("ECB CSV must contain the GBP and USD euro crosses")
    if found["GBP"][0] != found["USD"][0]:
        raise ValueError("ECB GBP and USD observations are not the same date")
    observation = found["GBP"][0]
    rate = usd_gbp_from_eur_cross(found["GBP"][1], found["USD"][1])
    return {
        "usd_to_gbp": rate,
        "dated": observation,
        "source": (
            f"{ECB_EXR_URL} observations {observation} fetched {fetched_on}; "
            f"EURGBP {found['GBP'][1]} / EURUSD {found['USD'][1]} rounded half-up to 5 d.p."
        ),
    }


@dataclass(frozen=True)
class DelegationDecision:
    allowed: bool
    reason: str
    failure_class: str
    complexity: str
    task_class: str
    model: str
    engine: str
    auth_route: str
    estimated_cost_gbp: str | None
    approval_id: str | None
    reserve_gbp: str | None = None
    policy: dict[str, Any] | None = None

    def evidence(self) -> dict[str, Any]:
        return {
            "complexity": self.complexity,
            "task_class": self.task_class,
            "model": self.model,
            "auth_route": self.auth_route,
            "reason": self.reason,
            "estimated_cost_gbp": self.estimated_cost_gbp,
            "approval_id": self.approval_id,
        }


def load_matrix(path: Path | None = None) -> dict[str, Any]:
    return json.loads((path or MATRIX_PATH).read_text(encoding="utf-8"))


def load_catalogue(path: Path | None = None) -> dict[str, Any]:
    return json.loads((path or CATALOGUE_PATH).read_text(encoding="utf-8"))


def canonical_shortlist_model(model: str, matrix: dict[str, Any] | None = None) -> str | None:
    """Map an alias onto a shortlist canonical id. Variants and other slugs do not match."""
    text = (model or "").strip()
    if not text or ":" in text:
        return None
    table = matrix if matrix is not None else load_matrix()
    slug = text.removeprefix("openrouter/")
    for entry in table["shortlist"]:
        canonical = entry["canonical"]
        names = {canonical, canonical.removeprefix("openrouter/"), *entry.get("aliases", [])}
        if text in names or slug in names:
            return canonical
    return None


def _decimal(value: Any) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError("amount is missing")
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("amount is not finite")
    return amount


def _fx_is_current(policy: dict[str, Any], *, now: datetime, max_age_days: int) -> tuple[bool, Decimal | None, str]:
    fx = policy.get("fx")
    if not isinstance(fx, dict) or "usd_to_gbp" not in fx or "dated" not in fx:
        return False, None, "paid admission requires a dated USD to GBP rate"
    try:
        dated = datetime.strptime(str(fx["dated"]), "%Y-%m-%d").replace(tzinfo=timezone.utc)
        rate = _decimal(fx["usd_to_gbp"])
    except (ValueError, ArithmeticError):
        return False, None, "paid admission requires a dated USD to GBP rate"
    if rate <= 0:
        return False, None, "paid admission requires a positive USD to GBP rate"
    age = (now.astimezone(timezone.utc) - dated).days
    if age < 0 or age > max_age_days:
        return False, None, f"FX dated {fx['dated']} is outside the {max_age_days}-day window"
    return True, rate, ""


def estimate_gbp(
    canonical: str,
    *,
    input_tokens: int,
    output_tokens: int,
    fx_rate: Decimal,
    catalogue: dict[str, Any],
) -> Decimal | None:
    slug = canonical.removeprefix("openrouter/")
    row = catalogue.get("models", {}).get(slug)
    if not isinstance(row, dict):
        return None
    if not row.get("on_initial_shortlist"):
        return None
    try:
        usd = (Decimal(input_tokens) * Decimal(row["prompt"])) + (
            Decimal(output_tokens) * Decimal(row["completion"])
        )
    except (KeyError, ArithmeticError, ValueError):
        return None
    if usd < 0:
        return None
    return (usd * fx_rate).quantize(Decimal("0.0001"), rounding=ROUND_UP)


def prepare_openrouter_dispatch(
    *,
    model: str,
    allowance: Any,
    attempt: int,
    policy: dict[str, Any],
    now: datetime | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    matrix: dict[str, Any] | None = None,
    catalogue: dict[str, Any] | None = None,
    task_class: str = "bounded-detail",
    engine: str = "opencode",
) -> DelegationDecision:
    """Decide whether one planned OpenRouter attempt may reserve spend. Does not reserve."""
    table = matrix if matrix is not None else load_matrix()
    prices = catalogue if catalogue is not None else load_catalogue()
    approval = table["approval"]
    approval_id = approval["id"]
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    complexity = "bounded" if task_class == "bounded-detail" else "open"
    if task_class != "bounded-detail":
        return DelegationDecision(
            False,
            "this class stays on the native subscription route",
            "permission",
            complexity,
            task_class,
            "",
            "",
            "subscription",
            None,
            approval_id,
        )
    if attempt != 1:
        return DelegationDecision(
            False,
            "no automatic paid retries",
            "permission",
            complexity,
            task_class,
            model,
            "opencode",
            "api",
            None,
            approval_id,
        )
    canonical = canonical_shortlist_model(model, table)
    if canonical is None:
        return DelegationDecision(
            False,
            "model is not on the approved GLM/DeepSeek shortlist",
            "permission",
            complexity,
            task_class,
            model,
            "opencode",
            "api",
            None,
            approval_id,
        )
    fresh, rate, fx_reason = _fx_is_current(
        policy, now=current, max_age_days=int(table["fx_max_age_days"])
    )
    if not fresh or rate is None:
        return DelegationDecision(
            False, fx_reason, "permission", complexity, task_class, canonical, "opencode", "api", None, approval_id,
        )
    budget = table["conservative_budget"]
    in_tokens = budget["input_tokens"] if input_tokens is None else input_tokens
    out_tokens = budget["output_tokens"] if output_tokens is None else output_tokens
    if in_tokens < 0 or out_tokens < 0:
        return DelegationDecision(
            False, "token budget must be zero or positive", "permission",
            complexity, task_class, canonical, "opencode", "api", None, approval_id,
        )
    estimate = estimate_gbp(
        canonical, input_tokens=in_tokens, output_tokens=out_tokens, fx_rate=rate, catalogue=prices,
    )
    if estimate is None or estimate <= 0:
        return DelegationDecision(
            False, "paid admission requires a current catalogue price for this model", "permission",
            complexity, task_class, canonical, "opencode", "api", None, approval_id,
        )
    task_cap = _decimal(approval["task_gbp"])
    try:
        named = _decimal(allowance)
    except (ValueError, ArithmeticError):
        return DelegationDecision(
            False, "paid API requires explicit task spend allowance", "permission",
            complexity, task_class, canonical, "opencode", "api", str(estimate), approval_id,
        )
    if named <= 0 or named > task_cap or estimate > task_cap or estimate > named:
        return DelegationDecision(
            False,
            f"task spend must be within £{task_cap} and cover the conservative estimate £{estimate}",
            "permission",
            complexity,
            task_class,
            canonical,
            "opencode",
            "api",
            str(estimate),
            approval_id,
        )
    monthly_cap = min(_decimal(policy["monthly_api_cap_gbp"]), _decimal(approval["monthly_gbp"]))
    run_value = policy.get("run_api_cap_gbp")
    run_cap = _decimal(approval["run_gbp"]) if run_value is None else min(_decimal(run_value), _decimal(approval["run_gbp"]))
    if estimate > monthly_cap or estimate > run_cap:
        return DelegationDecision(
            False,
            "allowance unavailable, terminal reservation or recorded overspend",
            "quota",
            complexity,
            task_class,
            canonical,
            "opencode",
            "api",
            str(estimate),
            approval_id,
        )
    narrowed = dict(policy)
    narrowed["monthly_api_cap_gbp"] = str(monthly_cap)
    narrowed["run_api_cap_gbp"] = str(run_cap)
    if engine != "openrouter":
        return DelegationDecision(
            False,
            "OpenCode 2.2.6 tag dc2ffcf sets agent steps and sends model limit.output as "
            "max_tokens or max_completion_tokens on a primary request. "
            "The same source retries a provider call up to 10 times, continues a length finish "
            "up to three times inside one step, and omits maxTokens on the title request. "
            "The seatbelt profile can write ~/.config/opencode, so a task-local steps or output "
            "value is not a fixed ceiling. "
            f"£{estimate} is an estimate, not a provider hard cap, so this attempt is not dispatched.",
            "permission",
            complexity,
            task_class,
            canonical,
            "opencode",
            "api",
            str(estimate),
            approval_id,
            reserve_gbp=None,
            policy=narrowed,
        )
    if input_tokens is None or output_tokens is None:
        return DelegationDecision(
            False,
            "the OpenRouter single request must name --max-input-tokens and --max-tokens",
            "permission", complexity, task_class, canonical, "openrouter", "api", str(estimate), approval_id,
        )
    budget = table["conservative_budget"]
    if input_tokens > int(budget["input_tokens"]) or output_tokens > int(budget["output_tokens"]):
        return DelegationDecision(
            False,
            "token bound exceeds the approved single-request budget",
            "permission", complexity, task_class, canonical, "openrouter", "api", str(estimate), approval_id,
        )
    if "task_api_cap_gbp" not in policy or "paid_retries" not in policy:
        return DelegationDecision(
            False,
            "cost policy must set task_api_cap_gbp and paid_retries",
            "permission", complexity, task_class, canonical, "openrouter", "api", str(estimate), approval_id,
        )
    if policy.get("paid_retries") is not False:
        return DelegationDecision(
            False,
            "no automatic paid retries",
            "permission", complexity, task_class, canonical, "openrouter", "api", str(estimate), approval_id,
        )
    try:
        file_task = _decimal(policy["task_api_cap_gbp"])
    except (ValueError, ArithmeticError):
        return DelegationDecision(
            False, "task_api_cap_gbp must be a positive amount", "permission",
            complexity, task_class, canonical, "openrouter", "api", str(estimate), approval_id,
        )
    if file_task <= 0 or file_task > task_cap or estimate > file_task:
        return DelegationDecision(
            False,
            f"worst-case spend £{estimate} exceeds the explicit task cap £{file_task}",
            "permission", complexity, task_class, canonical, "openrouter", "api", str(estimate), approval_id,
        )
    return DelegationDecision(
        True,
        "one OpenRouter request reserved at the worst case of its token bounds",
        "permission",
        complexity,
        task_class,
        canonical,
        "openrouter",
        "api",
        str(estimate),
        approval_id,
        reserve_gbp=str(estimate),
        policy=narrowed,
    )


def catalogue_usd(model: str, input_tokens: int, output_tokens: int) -> str | None:
    """USD for reported tokens at the stored catalogue price. None when the model is off the shortlist."""
    slug = model.removeprefix("openrouter/")
    row = load_catalogue().get("models", {}).get(slug)
    if not isinstance(row, dict) or not row.get("on_initial_shortlist"):
        return None
    try:
        usd = (Decimal(input_tokens) * Decimal(row["prompt"])) + (
            Decimal(output_tokens) * Decimal(row["completion"])
        )
    except (KeyError, ArithmeticError, ValueError):
        return None
    if usd < 0:
        return None
    return format(usd, "f")


class TableRouteError(ValueError):
    """The delegation table refused this task. No engine was substituted."""


@dataclass(frozen=True)
class TableRoute:
    engine: str
    model: str
    billing_route: str | None
    task_class: str
    reason: str


_NATIVE_FOR_PROVIDER = {"openai": "codex", "xai": "grok", "google": "gemini", "anthropic": "claude"}
_PAID_ENGINES = frozenset({"opencode", "openrouter"})
_TABLE_CLASSES = frozenset({"bounded-detail", "coordination", "consequential"})

# Codex model tier for each existing task class, used when a codex task names no
# model. Terra is the faster, lower-cost tier, Sol sits between, Astra is the
# highest-quality and slowest. This follows the provisional routing policy in
# docs/MODEL-ROUTING.md: bounded work on Terra, consequential implementation on
# Sol, coordination and architecture on Astra. The aliases are resolved to the
# newest listed release by ringer_gpt_latest.py. An explicit task model, and any
# task without a class, are never changed by this table.
CODEX_TIER_ALIAS_FOR_CLASS = {
    "bounded-detail": "gpt-latest-terra",
    "consequential": "gpt-latest-sol",
    "coordination": "gpt-latest-astra",
}


def codex_tier_alias(task_class: str) -> str:
    """The gpt-latest tier alias for a task class, or "" when the class has none."""
    return CODEX_TIER_ALIAS_FOR_CLASS.get((task_class or "").strip(), "")


def cheapest_shortlist_model() -> str:
    """The shortlist model with the lower catalogue USD at the conservative token budget."""
    table = load_matrix()
    budget = table["conservative_budget"]
    best_model = ""
    best_amount: Decimal | None = None
    for entry in table["shortlist"]:
        usd = catalogue_usd(
            entry["canonical"], int(budget["input_tokens"]), int(budget["output_tokens"]),
        )
        if usd is None:
            continue
        amount = Decimal(usd)
        if best_amount is None or amount < best_amount:
            best_model = entry["canonical"]
            best_amount = amount
    if not best_model:
        raise TableRouteError("the shortlist has no catalogue price")
    return best_model


def _passthrough(engine: str, model: str, billing_route: str | None, task_class: str, reason: str) -> TableRoute:
    return TableRoute(engine, model, billing_route, task_class, reason)


def _native_route(
    *,
    engine: str,
    model: str,
    billing_route: str | None,
    task_class: str,
    configured_engines: set[str],
    allow_api: bool,
) -> TableRoute:
    from ringer_capabilities import provider_for_model

    provider = provider_for_model(model)
    if provider in _NATIVE_FOR_PROVIDER:
        required = _NATIVE_FOR_PROVIDER[provider]
        if engine not in {required, "auto"}:
            raise TableRouteError(f"{task_class or 'subscription'} model belongs on {required}")
        if required not in configured_engines:
            raise TableRouteError(f"{required} is not configured")
        if billing_route == "api" and not allow_api:
            raise TableRouteError("this class stays on the subscription route")
        if billing_route not in {None, "subscription", "api"}:
            raise TableRouteError(f"unsupported billing_route {billing_route!r}")
        route = billing_route or "subscription"
        return TableRoute(required, model, route, task_class, f"{required} subscription route")
    if engine == "auto":
        raise TableRouteError("name the subscription model or a configured native engine")
    if engine not in {"codex", "grok", "gemini", "claude"}:
        raise TableRouteError("name the subscription harness for this class")
    if engine not in configured_engines:
        raise TableRouteError(f"{engine} is not configured")
    if billing_route == "api" and not allow_api:
        raise TableRouteError("this class stays on the subscription route")
    return _passthrough(engine, model, billing_route, task_class, "explicit subscription route")


def _bounded_shortlist(
    *,
    engine: str,
    model: str,
    billing_route: str | None,
    allowance: Any,
    configured_engines: set[str],
    policy: dict[str, Any] | None,
    now: datetime | None,
) -> TableRoute:
    if billing_route not in {None, "api"}:
        return _passthrough(engine, model, billing_route, "bounded-detail", "billing label left for the route gate")
    if policy is None:
        raise TableRouteError("paid dispatch requires a billing policy")
    if engine == "opencode":
        return _passthrough(
            engine, model, billing_route or "api", "bounded-detail",
            "OpenCode stays refused; admission does not dispatch it",
        )
    if "openrouter" not in configured_engines:
        raise TableRouteError("openrouter engine is not configured")
    if engine not in {"openrouter", "auto"}:
        raise TableRouteError("shortlist work uses the openrouter engine")
    table = load_matrix()
    if allowance is None:
        raise TableRouteError("paid API requires explicit task spend allowance")
    selected = select_bounded_worker(policy=policy, now=now)
    if not selected.allowed or not selected.estimated_cost_gbp:
        raise TableRouteError(selected.reason)
    chosen = model or selected.model
    canonical = canonical_shortlist_model(chosen, table)
    if canonical is None:
        raise TableRouteError("model is not on the approved GLM/DeepSeek shortlist")
    budget = table["conservative_budget"]
    named = prepare_openrouter_dispatch(
        model=canonical,
        allowance=allowance,
        attempt=1,
        policy=policy,
        now=now,
        input_tokens=int(budget["input_tokens"]),
        output_tokens=int(budget["output_tokens"]),
        task_class="bounded-detail",
        engine="openrouter",
    )
    if not named.allowed or named.estimated_cost_gbp is None:
        raise TableRouteError(named.reason)
    if Decimal(named.estimated_cost_gbp) > Decimal(selected.estimated_cost_gbp):
        raise TableRouteError(
            f"explicit model {canonical} is more expensive than the table's shortlist choice {selected.model}"
        )
    return TableRoute(
        "openrouter", canonical, "api", "bounded-detail",
        f"table chose {selected.model}; this task uses {canonical}",
    )


def route_from_table(
    *,
    engine: str,
    model: str,
    billing_route: str | None,
    task_class: str,
    allowance: Any,
    configured_engines: set[str],
    policy: dict[str, Any] | None,
    now: datetime | None = None,
) -> TableRoute:
    """Choose or check one task against registry/delegation-matrix.json.

    A missing class does not become bounded-detail. Coordination and
    consequential work never move to OpenRouter. An explicit bounded-detail
    shortlist model may only confirm the table's choice or name a cheaper
    or equal one. OpenCode is never selected.
    """
    from ringer_capabilities import provider_for_model

    provider = provider_for_model(model)
    if task_class and task_class not in _TABLE_CLASSES:
        raise TableRouteError(f"unknown task_class {task_class!r}")
    paid = engine in _PAID_ENGINES or provider == "openrouter"
    if task_class in {"coordination", "consequential"}:
        if paid or engine == "auto" and provider == "openrouter":
            raise TableRouteError("this class stays on the native subscription route")
        return _native_route(
            engine=engine, model=model, billing_route=billing_route, task_class=task_class,
            configured_engines=configured_engines, allow_api=False,
        )
    if task_class == "bounded-detail":
        if provider in _NATIVE_FOR_PROVIDER and engine not in _PAID_ENGINES:
            return _native_route(
                engine=engine, model=model, billing_route=billing_route, task_class=task_class,
                configured_engines=configured_engines, allow_api=True,
            )
        if paid or engine == "auto":
            if billing_route not in {None, "api"}:
                return _passthrough(engine, model, billing_route, task_class, "billing label left for the route gate")
            return _bounded_shortlist(
                engine=engine, model=model, billing_route=billing_route, allowance=allowance,
                configured_engines=configured_engines, policy=policy, now=now,
            )
        return _passthrough(engine, model, billing_route, task_class, "custom engine left unchanged")
    if paid and billing_route == "api":
        if policy is None:
            raise TableRouteError("paid dispatch requires a billing policy")
        raise TableRouteError(
            "set task_class to bounded-detail; a missing class is not the table's bounded-detail row"
        )
    return _passthrough(engine, model, billing_route, task_class, "explicit route left unchanged")


def select_bounded_worker(
    *,
    policy: dict[str, Any],
    now: datetime | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
) -> DelegationDecision:
    """Pick the cheapest shortlist model whose estimate fits the task cap."""
    table = load_matrix()
    best: DelegationDecision | None = None
    best_amount: Decimal | None = None
    for entry in table["shortlist"]:
        bounds = table["conservative_budget"]
        decision = prepare_openrouter_dispatch(
            model=entry["canonical"],
            allowance=table["approval"]["task_gbp"],
            attempt=1,
            policy=policy,
            now=now,
            input_tokens=int(bounds["input_tokens"]) if input_tokens is None else input_tokens,
            output_tokens=int(bounds["output_tokens"]) if output_tokens is None else output_tokens,
            task_class="bounded-detail",
            engine="openrouter",
        )
        if not decision.allowed or decision.estimated_cost_gbp is None:
            continue
        amount = Decimal(decision.estimated_cost_gbp)
        if best_amount is None or amount < best_amount:
            best = decision
            best_amount = amount
    if best is None:
        return prepare_openrouter_dispatch(
            model=table["shortlist"][0]["canonical"],
            allowance=table["approval"]["task_gbp"],
            attempt=1,
            policy=policy,
            now=now,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
    return best
