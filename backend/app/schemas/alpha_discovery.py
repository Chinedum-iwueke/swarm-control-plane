from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.contracts.discovery_investigation import Investigation
from app.schemas.alpha_campaign import AlphaDatasetBinding

_DIGEST = r"^[0-9a-f]{64}$"
_COMMIT = r"^[0-9a-f]{40,64}$"
_KEY = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_RESAMPLING_POLICY = "left_closed_left_labeled_complete_bars"
_LEGACY_RESAMPLING_POLICY = "right_closed_left_labeled_complete_bars"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AlphaResearchBudget(StrictModel):
    maximum_cycles: int = Field(ge=1, le=168)
    maximum_hypotheses: int = Field(ge=2, le=500)
    maximum_total_trials: int = Field(ge=1, le=50_000)
    maximum_variants_per_hypothesis: int = Field(ge=1, le=256)
    maximum_candidates_per_cycle: int = Field(ge=2, le=20)
    cadence_seconds: int = Field(ge=60, le=86_400)
    maximum_consecutive_failures: int = Field(ge=1, le=20)
    question_queue_low_watermark: int = Field(default=12, ge=2, le=100)
    maximum_parallel_campaigns: int = Field(default=3, ge=1, le=8)


class AlphaCoverageReplanningPolicy(StrictModel):
    envelope_start: datetime
    envelope_end: datetime
    maximum_successors: int = Field(default=2, ge=1, le=3, strict=True)
    selection_policy: Literal["latest_common_eligible_interval"] = "latest_common_eligible_interval"
    outcome_search_allowed: Literal[False] = False

    @model_validator(mode="after")
    def bounded_envelope(self):
        if self.envelope_start.tzinfo is None or self.envelope_end.tzinfo is None:
            raise ValueError("coverage envelope must be timezone aware")
        duration = self.envelope_end - self.envelope_start
        if not timedelta(days=365) <= duration <= timedelta(days=1095):
            raise ValueError("coverage envelope must span 365 to 1095 days")
        return self


class AlphaHistoricalWindowPolicy(StrictModel):
    primary_policy: Literal["latest_complete_utc_year"] = "latest_complete_utc_year"
    primary_duration_days: Literal[365] = 365
    coverage_replanning: AlphaCoverageReplanningPolicy | None = None
    deep_validation_max_days: int = Field(default=1095, ge=365, le=1095)
    deep_validation_requires: list[
        Literal[
            "primary_window_survivor",
            "independent_review_complete",
            "explicit_followup_contract",
        ]
    ] = Field(
        default_factory=lambda: [
            "primary_window_survivor",
            "independent_review_complete",
            "explicit_followup_contract",
        ],
        min_length=3,
        max_length=3,
    )


class AlphaDiscoveryCatalogBinding(StrictModel):
    producer_receipt_id: uuid.UUID
    receipt_digest: str = Field(pattern=_DIGEST)
    source_commit: str = Field(pattern=_COMMIT)
    allowed_venues: list[Literal["bybit", "binance"]] = Field(
        min_length=1, max_length=2
    )
    selection_policy: Literal["point_in_time_pre_outcome"] = "point_in_time_pre_outcome"
    maximum_assets_per_hypothesis: int = Field(default=100, ge=1, le=128)
    large_basket_threshold: int = Field(default=20, ge=2, le=100)
    large_basket_policy: Literal[
        "point_in_time_overlap_liquidity_and_compute_admission"
    ] = "point_in_time_overlap_liquidity_and_compute_admission"


class AlphaReusableStrategy(StrictModel):
    hypothesis_id: str = Field(pattern=_KEY, max_length=180)
    title: str = Field(min_length=3, max_length=500)
    description: str = Field(min_length=10, max_length=4000)
    hypothesis_family: str = Field(pattern=_KEY, max_length=180)
    strategy: str = Field(pattern=_KEY, max_length=180)
    input_mode: Literal["single_instrument", "aligned_basket"]
    maximum_instruments: int = Field(ge=1, le=128)
    signal_timeframes: list[str] = Field(min_length=1, max_length=20)
    variant_count: int = Field(ge=1, le=1_000_000)
    logging_requirements: list[str] = Field(max_length=200)
    reuse_blockers: list[str] = Field(max_length=50)
    bounded_weekly_reuse_eligible: bool
    contract_path: str = Field(
        pattern=r"^research/hypotheses/[A-Za-z0-9._-]+\.yaml$", max_length=300
    )
    contract_digest: str = Field(pattern=_DIGEST)
    research_contract: dict | None = None
    research_contract_digest: str | None = Field(default=None, pattern=_DIGEST)


class AlphaStrategyCapabilityCatalog(StrictModel):
    schema_version: Literal[
        "alpha-strategy-capability-catalog-v1.0.0",
        "alpha-strategy-capability-catalog-v1.1.0",
    ]
    source_commit: str = Field(pattern=_COMMIT)
    capabilities: list[AlphaReusableStrategy] = Field(min_length=1, max_length=200)
    capital_or_order_authority: Literal[False]
    claim_boundary: str = Field(min_length=20, max_length=2000)
    catalog_digest: str = Field(pattern=_DIGEST)

    @model_validator(mode="after")
    def unique_capabilities(self):
        identities = [item.hypothesis_id for item in self.capabilities]
        if len(identities) != len(set(identities)):
            raise ValueError("strategy capability identities must be unique")
        if self.schema_version == "alpha-strategy-capability-catalog-v1.1.0" and any(
            item.research_contract is None or item.research_contract_digest is None
            for item in self.capabilities
        ):
            raise ValueError(
                "v1.1 strategy capabilities require immutable research semantics"
            )
        return self


class HandoffReviewRepair(StrictModel):
    engineering_feedback: bool = Field(default=False, strict=True, exclude_if=lambda v: not v)
    max_model_calls: Literal[32]
    max_tool_calls: Literal[8]
    max_repairs: Literal[2]
    max_work_units: Literal[2000000]
    rejected_method_task_id: uuid.UUID | None = None
    rejected_packet_digest: str | None = Field(default=None, pattern=_DIGEST)

    @model_validator(mode='after')
    def paired_rejection(self):
        if (self.rejected_method_task_id is None) != (self.rejected_packet_digest is None):
            raise ValueError('Bind both rejected task and exact packet or neither')
        return self


class AcceptedRequirementsSuccessor(StrictModel):
    review_repair: HandoffReviewRepair | None = Field(default=None, exclude_if=lambda v: v is None)
    method_task_id: uuid.UUID
    coverage_task_id: uuid.UUID
    handoff_digest: str = Field(pattern=_DIGEST)


class ExternalSeed(StrictModel):
    kind: Literal["public_topic", "nomination"]
    publication_id: uuid.UUID | None = None
    approval_digest: str | None = Field(default=None, pattern=_DIGEST)

    @model_validator(mode="after")
    def bound(self):
        required = self.kind == "nomination"
        if (self.publication_id is not None) != required or (self.approval_digest is not None) != required:
            raise ValueError("Only nominated publications require both routing bindings")
        return self


class AlphaResearchMandateCreate(StrictModel):
    external_seed: ExternalSeed | None = Field(default=None, exclude_if=lambda v: v is None)
    investigation: Investigation | None = Field(default=None, exclude_if=lambda value: value is None)
    investigation_mode: Literal["adaptive_v1", "adaptive_v2", "fixed"] = "adaptive_v1"
    accepted_requirements_successor: AcceptedRequirementsSuccessor | None = Field(
        default=None, exclude_if=lambda value: value is None)
    deadline_recovery_parent: uuid.UUID | None = Field(default=None, exclude_if=lambda value: value is None)
    storage_replay_digest: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$',
                                             exclude_if=lambda value: value is None)
    interrupted_reading_digest: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$',
                                                  exclude_if=lambda value: value is None)
    mandate_key: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,179}$")
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    objective: str = Field(min_length=20, max_length=4000)
    discovery_enabled: bool = Field(default=True, strict=True)
    campaign_activation_policy: Literal['explicit_founder', 'mandate_delegated'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    valid_from: datetime
    valid_until: datetime
    bulletproof_source_commit: str = Field(pattern=_COMMIT)
    execution_window_start: datetime
    execution_window_end: datetime
    dataset_bindings: list[AlphaDatasetBinding] = Field(min_length=1, max_length=256)
    discovery_catalog: AlphaDiscoveryCatalogBinding | None = None
    strategy_catalog: AlphaStrategyCapabilityCatalog
    allowed_venues: list[Literal["bybit", "binance"]] = Field(
        min_length=1, max_length=2
    )
    # Discovery authority covers the registered catalogue, not one execution basket.
    allowed_instruments: list[str] = Field(min_length=1, max_length=4096)
    minimum_liquidity_usd: float = Field(ge=0, le=10_000_000_000)
    historical_window_policy: AlphaHistoricalWindowPolicy | None = None
    mandate_kind: Literal["canonical_weekly", "canonical_monthly", "thematic"] = (
        "canonical_weekly"
    )
    parent_mandate_digest: str | None = Field(default=None, pattern=_DIGEST)
    budget: AlphaResearchBudget
    created_by: str = Field(pattern=_KEY, max_length=150)
    authority: Literal["no_capital_research"] = "no_capital_research"
    may_change_code: Literal[False] = False
    may_enter_shadow: Literal[False] = False
    may_place_orders: Literal[False] = False
    may_allocate_capital: Literal[False] = False
    may_self_evaluate: Literal[False] = False

    @model_validator(mode="after")
    def bounded_authority_window(self):
        if self.external_seed and (
            self.investigation or not self.discovery_enabled or self.investigation_mode == "fixed"
            or self.budget.maximum_cycles != 1 or self.budget.maximum_parallel_campaigns != 1
            or self.campaign_activation_policy != "explicit_founder"
            or len(self.objective)>1000
        ):
            raise ValueError("External session requires a single adaptive cycle, explicit activation and at most two hours")
        if self.investigation and (
            self.objective != self.investigation.question or not self.discovery_enabled
            or self.budget.maximum_cycles != 1 or self.campaign_activation_policy != "explicit_founder"
            or self.deadline_recovery_parent or self.accepted_requirements_successor
        ):
            raise ValueError("Investigations require a matching single-cycle explicit discovery mandate")
        if self.accepted_requirements_successor and (
                self.discovery_enabled or self.campaign_activation_policy != 'explicit_founder'
                or self.deadline_recovery_parent or self.interrupted_reading_digest
                or self.budget.maximum_cycles != 1 or self.budget.maximum_parallel_campaigns != 1):
            raise ValueError('Accepted handoff requires exclusive, explicitly activated authority')
        if self.storage_replay_digest and not self.deadline_recovery_parent:
            raise ValueError('Storage replay requires a named recovery parent')
        if self.deadline_recovery_parent and (self.discovery_enabled or self.interrupted_reading_digest
                or self.campaign_activation_policy != 'explicit_founder' or self.budget.maximum_cycles != 1
                or self.budget.maximum_parallel_campaigns != 1):
            raise ValueError('Deadline recovery requires a single, explicitly activated method campaign')
        if self.interrupted_reading_digest and (self.discovery_enabled or
                self.campaign_activation_policy != 'explicit_founder'):
            raise ValueError('Interrupted reading requires separate explicit activation')
        values = (
            self.valid_from,
            self.valid_until,
            self.execution_window_start,
            self.execution_window_end,
        )
        if any(item.tzinfo is None for item in values):
            raise ValueError("mandate and execution clocks must be timezone aware")
        duration = self.valid_until - self.valid_from
        if self.external_seed and duration > timedelta(hours=2):
            raise ValueError("External session exceeds two hours")
        maximum = timedelta(days=31 if self.mandate_kind == "canonical_monthly" else 7)
        if duration <= timedelta(0) or duration > maximum:
            if self.mandate_kind == "canonical_monthly":
                raise ValueError("monthly mandates must be no longer than 31 days")
            raise ValueError("research mandates must be no longer than seven days")
        if self.execution_window_end <= self.execution_window_start:
            raise ValueError("execution window must be increasing")
        if self.historical_window_policy is not None:
            duration = self.execution_window_end - self.execution_window_start
            if duration != timedelta(
                days=self.historical_window_policy.primary_duration_days
            ):
                raise ValueError(
                    "the primary execution window must be the exact latest complete year"
                )
            replanning = self.historical_window_policy.coverage_replanning
            if replanning is not None and not (
                replanning.envelope_start <= self.execution_window_start
                < self.execution_window_end <= replanning.envelope_end
            ):
                raise ValueError("primary window must lie within the coverage envelope")
        if self.mandate_kind == "thematic" and self.parent_mandate_digest is None:
            raise ValueError("thematic mandates require a canonical parent digest")
        if (
            self.mandate_kind in {"canonical_weekly", "canonical_monthly"}
            and self.parent_mandate_digest
        ):
            raise ValueError("canonical mandates cannot declare a parent mandate")
        normalized = [item.upper() for item in self.allowed_instruments]
        if len(normalized) != len(set(normalized)):
            raise ValueError("allowed instruments must be unique")
        return self


class AlphaResearchMandateApproval(StrictModel):
    expected_mandate_digest: str = Field(pattern=_DIGEST)
    actor: str = Field(pattern=_KEY, max_length=150)
    reason: str = Field(min_length=10, max_length=2000)


class AlphaResearchMandateRenewal(StrictModel):
    source_mandate_id: uuid.UUID
    expected_source_mandate_digest: str = Field(pattern=_DIGEST)
    cadence: Literal["weekly", "monthly"]
    objective: str = Field(min_length=20, max_length=4000)
    created_by: str = Field(pattern=_KEY, max_length=150)


class AlphaMandateCanonicalization(StrictModel):
    expected_mandate_digest: str = Field(pattern=_DIGEST)
    actor: str = Field(pattern=_KEY, max_length=150)
    reason: str = Field(min_length=10, max_length=2000)


class AlphaDiscoveryGroundingRecovery(StrictModel):
    expected_mandate_digest: str = Field(pattern=_DIGEST)
    expected_cycle_id: uuid.UUID
    actor: Literal["founder-operator"]
    reason: str = Field(min_length=10, max_length=2000)


class AlphaDiscoveryCampaignPreparation(StrictModel):
    expected_mandate_digest: str = Field(pattern=_DIGEST)
    expected_cycle_id: uuid.UUID
    actor: str = Field(pattern=_KEY, max_length=150)
    reason: str = Field(min_length=10, max_length=2000)


class AlphaDiscoveryStageRetry(StrictModel):
    expected_mandate_digest: str = Field(pattern=_DIGEST)
    expected_cycle_id: uuid.UUID
    actor: str = Field(pattern=_KEY, max_length=150)
    reason: str = Field(min_length=10, max_length=2000)


class AlphaDataAdmissionRecovery(StrictModel):
    expected_mandate_digest: str = Field(pattern=_DIGEST)
    expected_cycle_id: uuid.UUID
    expected_task_id: uuid.UUID
    actor: Literal["founder-operator"]
    reason: str = Field(min_length=10, max_length=2000)


class AlphaFounderResearchIdeaCreate(StrictModel):
    mandate_id: uuid.UUID
    expected_mandate_digest: str = Field(pattern=_DIGEST)
    idea: str = Field(min_length=20, max_length=12000)
    submitted_by: Literal["founder-operator"]
    conversation_id: uuid.UUID | None = None
    recovery_candidate_id: uuid.UUID | None = None
    expected_recovery_candidate_digest: str | None = Field(default=None, pattern=_DIGEST)
    requirements_rejection_event_id: int | None = Field(default=None, strict=True, ge=1)
    expected_requirements_rejection_digest: str | None = Field(default=None, pattern=_DIGEST)
    native_feasibility_task_id: uuid.UUID | None = None
    expected_native_feasibility_digest: str | None = Field(default=None, pattern=_DIGEST)
    minimum_history_days: int = Field(default=365, ge=365, le=3650)
    maximum_variants: int = Field(default=8, ge=1, le=8)
    minimum_instruments: int = Field(default=1, ge=1, le=128)
    maximum_instruments: int = Field(default=100, ge=1, le=128)
    universe_selection_policy: Literal["preregistered_point_in_time"] = (
        "preregistered_point_in_time"
    )
    universe_slices: list[Literal["stable", "volatile", "all_eligible"]] = Field(
        default_factory=lambda: ["all_eligible"], min_length=1, max_length=3
    )

    @model_validator(mode="after")
    def ordered_instrument_bounds(self):
        if (self.native_feasibility_task_id is None) != (self.expected_native_feasibility_digest is None):
            raise ValueError("native correction requires both task identity and evidence digest")
        if self.native_feasibility_task_id is not None and (
            self.recovery_candidate_id is None or self.requirements_rejection_event_id is not None
        ):
            raise ValueError("native correction requires a retained candidate and cannot impersonate independent review")
        if (self.recovery_candidate_id is None) != (self.expected_recovery_candidate_digest is None):
            raise ValueError("retained recovery requires both candidate identity and digest")
        if (self.requirements_rejection_event_id is None) != (self.expected_requirements_rejection_digest is None):
            raise ValueError("method correction requires both rejection event and subject digest")
        if self.requirements_rejection_event_id is not None and self.recovery_candidate_id is None:
            raise ValueError("method correction requires an explicit retained candidate")
        if self.minimum_instruments > self.maximum_instruments:
            raise ValueError("minimum instruments cannot exceed maximum instruments")
        return self


class AlphaFounderResearchIdeaResponse(StrictModel):
    id: uuid.UUID
    mandate_id: uuid.UUID
    cycle_id: uuid.UUID | None
    conversation_id: uuid.UUID | None
    submitted_by: str
    idea: str
    constraints: dict
    idea_digest: str
    status: str
    created_at: datetime
    updated_at: datetime


class AlphaDiscoveryDataRequirement(StrictModel):
    venue: Literal["bybit", "binance"]
    instrument: str = Field(pattern=r"^[A-Z0-9_-]+$", max_length=50)
    timeframe: Literal["1m"]
    instruments: list[str] = Field(default_factory=list, max_length=128)
    research_timeframe: str = Field(
        default="1m",
        pattern=r"^(?:[1-9][0-9]{0,3}m|[1-9][0-9]{0,2}h|[1-9][0-9]{0,2}d)$",
    )
    resampling_policy: Literal["left_closed_left_labeled_complete_bars"] = (
        _RESAMPLING_POLICY
    )
    required_fields: list[str] = Field(min_length=1, max_length=1024)
    minimum_history_observations: int = Field(ge=500, le=100_000_000)
    liquidity_floor_usd: float = Field(ge=0, le=10_000_000_000)

    @field_validator("resampling_policy", mode="before")
    @classmethod
    def normalize_resampling_policy(cls, value):
        return _RESAMPLING_POLICY if value == _LEGACY_RESAMPLING_POLICY else value

    @model_validator(mode="after")
    def normalized_basket(self):
        instruments = self.instruments or [self.instrument]
        normalized = [item.upper() for item in instruments]
        if self.instrument not in normalized:
            raise ValueError("primary instrument must be included in the basket")
        if len(normalized) != len(set(normalized)):
            raise ValueError("basket instruments must be unique")
        if any(
            not item.replace("-", "").replace("_", "").isalnum() for item in normalized
        ):
            raise ValueError("basket instruments must be exchange-safe identifiers")
        self.instruments = normalized
        return self


class AlphaDiscoveryParameterBudget(StrictModel):
    maximum_parameters: int = Field(ge=1, le=20)
    maximum_variants: int = Field(ge=1, le=256)
    parameter_names: list[str] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def names_fit_budget(self):
        if len(self.parameter_names) > self.maximum_parameters:
            raise ValueError("parameter names exceed the declared parameter budget")
        if len(self.parameter_names) != len(set(self.parameter_names)):
            raise ValueError("parameter names must be unique")
        return self


class AlphaRepresentationBasketMember(StrictModel):
    instrument: str = Field(pattern=r"^[A-Z0-9_-]+$", max_length=50)
    role: Literal["primary", "predictor", "control", "hedge"]
    legacy_groups: list[Literal["stable", "volatile"]] = Field(
        default_factory=list, max_length=2
    )
    selection_rationale: str = Field(min_length=20, max_length=2000)


class AlphaRepresentationTransformation(StrictModel):
    @model_validator(mode="before")
    @classmethod
    def strict_lag(cls, value):
        if isinstance(value, dict):
            parameters = value.get("parameters", {})
            if isinstance(parameters, dict) and "lag" in parameters:
                lag = parameters["lag"]
                if type(lag) is not int or not 0 <= lag <= 100_000:
                    raise ValueError("rolling lag must be an integer between 0 and 100000")
        return value

    output_field: str = Field(pattern=r"^[a-z][a-z0-9_]{0,99}$")
    operation: Literal[
        "identity",
        "simple_return",
        "log_return",
        "natural_log",
        "log1p",
        "fractional_difference",
        "rolling_zscore",
        "realized_volatility",
        "spread",
        "ratio",
        "cross_sectional_rank",
    ]
    input_fields: list[str] = Field(min_length=1, max_length=128)
    parameters: dict[str, float | int] = Field(default_factory=dict)
    fit_policy: Literal["stateless", "train_only"]
    rationale: str = Field(min_length=20, max_length=2000)

    @model_validator(mode="after")
    def operation_contract(self):
        if self.operation in {"identity", "natural_log", "log1p", "simple_return", "log_return"}:
            if len(self.input_fields) != 1:
                raise ValueError(f"{self.operation} requires one input")
            expected = set() if self.operation in {"identity", "natural_log", "log1p"} else {"periods"}
            if set(self.parameters) != expected:
                raise ValueError(f"{self.operation} parameters are invalid")
            if (
                self.operation in {"simple_return", "log_return"}
                and not 1 <= int(self.parameters["periods"]) <= 10_000
            ):
                raise ValueError("return periods are outside the bounded range")
            if self.operation in {"natural_log", "log1p"} and self.fit_policy != "stateless":
                raise ValueError(f"{self.operation} is stateless")
        elif self.operation == "fractional_difference":
            if len(self.input_fields) != 1 or set(self.parameters) != {
                "d",
                "weight_threshold",
            }:
                raise ValueError("fractional difference parameters are invalid")
            if not 0 < float(self.parameters["d"]) < 0.5:
                raise ValueError("fractional difference d must be between 0 and 0.5")
            if not 1e-8 <= float(self.parameters["weight_threshold"]) <= 0.1:
                raise ValueError("fractional difference threshold is invalid")
            if self.fit_policy != "train_only":
                raise ValueError("fractional difference selection must be train-only")
        elif self.operation in {"rolling_zscore", "realized_volatility"}:
            if len(self.input_fields) != 1 or set(self.parameters) not in ({"window"}, {"window", "lag"}):
                raise ValueError(f"{self.operation} parameters are invalid")
            if not 2 <= int(self.parameters["window"]) <= 100_000:
                raise ValueError("rolling window is outside the bounded range")
        elif self.operation in {"spread", "ratio"}:
            if len(self.input_fields) != 2 or self.parameters:
                raise ValueError(f"{self.operation} requires two inputs")
        elif self.operation == "cross_sectional_rank":
            if len(self.input_fields) < 2 or set(self.parameters) != {"target_index"}:
                raise ValueError(
                    "cross-sectional rank requires multiple inputs and one target_index"
                )
            target_index = int(self.parameters["target_index"])
            if not 0 <= target_index < len(self.input_fields):
                raise ValueError(
                    "cross-sectional rank target_index is outside its input list"
                )
        return self


class AlphaScientificRequirements(StrictModel):
    """Proposed support minima, not an observation or approval receipt."""

    research_bar_minutes: int = Field(strict=True, ge=1)
    feature_warmup_bars: int = Field(strict=True, ge=0)
    minimum_training_bars: int = Field(strict=True, ge=1)
    minimum_validation_bars: int = Field(strict=True, ge=1)
    minimum_test_bars: int = Field(strict=True, ge=1)
    target_horizon_bars: int = Field(strict=True, ge=1)
    purge_bars: int = Field(strict=True, ge=0)
    embargo_bars: int = Field(strict=True, ge=0)
    minimum_scientific_window_days: int = Field(strict=True, ge=365, le=1095)
    smoke_bars: int = Field(strict=True, ge=1)
    minimum_event_support: dict[str, int]
    rationale: str = Field(min_length=20)

    @model_validator(mode="after")
    def artifact_resource_budget(self):
        from app.contracts.scientific_definitions import require_resource_budget
        require_resource_budget(self.model_dump(mode="json"))
        return self

    @field_validator("minimum_event_support", mode="before")
    @classmethod
    def positive_event_counts(cls, value):
        if not isinstance(value, dict) or any(
            not isinstance(key, str) or not key or type(count) is not int or count < 1
            for key, count in value.items()
        ):
            raise ValueError("event support must contain named positive integer counts")
        return value


class AlphaQuantileSupportPlan(StrictModel):
    gate: str = Field(min_length=1, max_length=200)
    partition: Literal["training", "validation", "test"]
    quantile: float = Field(strict=True, gt=0, lt=1)
    threshold_policy: Literal[
        "fixed_training_linear_strict_upper_tail",
        "fixed_training_linear_strict_lower_tail",
    ]


class AlphaScientificSpecification(StrictModel):
    """Preregistered method definitions; completeness is not scientific approval."""

    target_equation: str = Field(min_length=20)
    estimator: str = Field(min_length=20)
    threshold_rule: str = Field(min_length=20)
    control_rule: str = Field(min_length=20)
    uncertainty_procedure: str = Field(min_length=20)
    split_and_update_policy: str = Field(min_length=20)
    missing_data_policy: str = Field(min_length=20)
    event_support_rationale: str = Field(min_length=20)
    falsification_rule: str = Field(min_length=20)
    quantile_support_plan: list[AlphaQuantileSupportPlan] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def artifact_resource_budget(self):
        from app.contracts.scientific_definitions import require_resource_budget
        require_resource_budget(self.model_dump(mode="json"))
        return self

    @field_validator("*", mode="after")
    @classmethod
    def no_placeholder(cls, value):
        if not isinstance(value, str):
            return value
        if value.strip().lower() in {"tbd", "todo", "to be determined", "to be determined later", "not yet specified", "not applicable"}:
            raise ValueError("scientific method must be specified, not deferred")
        return value


class AlphaRepresentationPlan(StrictModel):
    schema_version: Literal["adaptive-representation-plan-v1.0.0"]
    candidate_key: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,179}$")
    venue: Literal["bybit", "binance"]
    instrument: str = Field(pattern=r"^[A-Z0-9_-]+$", max_length=50)
    instruments: list[str] = Field(min_length=1, max_length=128)
    basket_members: list[AlphaRepresentationBasketMember] = Field(
        min_length=1, max_length=128
    )
    source_timeframe: Literal["1m"]
    research_timeframe: str = Field(
        pattern=r"^(?:[1-9][0-9]{0,3}m|[1-9][0-9]{0,2}h|[1-9][0-9]{0,2}d)$"
    )
    resampling_policy: Literal["left_closed_left_labeled_complete_bars"]
    required_fields: list[str] = Field(min_length=1, max_length=1024)
    minimum_history_observations: int = Field(ge=500, le=100_000_000)
    liquidity_floor_usd: float = Field(ge=0, le=10_000_000_000)
    transformations: list[AlphaRepresentationTransformation] = Field(
        min_length=1, max_length=256
    )
    transformation_rationale: str = Field(min_length=20, max_length=4000)
    rejected_alternatives: list[str] = Field(min_length=1, max_length=20)
    selection_data_boundary: Literal["metadata_predictors_only_no_targets"]
    outcome_data_consulted: Literal[False]
    scientific_requirements: AlphaScientificRequirements | None = None
    scientific_specification: AlphaScientificSpecification | None = None
    design_decisions: list[dict] = Field(default_factory=list, max_length=128)

    @field_validator("resampling_policy", mode="before")
    @classmethod
    def normalize_resampling_policy(cls, value):
        return _RESAMPLING_POLICY if value == _LEGACY_RESAMPLING_POLICY else value

    @model_validator(mode="after")
    def normalized_basket(self):
        if self.scientific_requirements is not None:
            req = self.scientific_requirements
            minutes = int(self.research_timeframe[:-1]) * {"m": 1, "h": 60, "d": 1440}[self.research_timeframe[-1]]
            if req.research_bar_minutes != minutes:
                raise ValueError("scientific requirements differ from representation timeframe")
            if req.smoke_bars * minutes > 31 * 1440:
                raise ValueError("smoke support exceeds the 31-day boundary")
        self.instruments = [item.upper() for item in self.instruments]
        if self.instrument not in self.instruments:
            raise ValueError("primary instrument must be included in the basket")
        if len(self.instruments) != len(set(self.instruments)):
            raise ValueError("basket instruments must be unique")
        members = [item.instrument for item in self.basket_members]
        if members != self.instruments:
            raise ValueError("basket member order must match instruments")
        primaries = [
            item.instrument for item in self.basket_members if item.role == "primary"
        ]
        if primaries != [self.instrument]:
            raise ValueError(
                "the declared instrument must be the sole primary basket member"
            )
        available = {
            f"{instrument}__{field}"
            for instrument in self.instruments
            for field in ("open", "high", "low", "close", "volume", "quote_volume")
        }
        outputs = set()
        for transformation in self.transformations:
            if any(item not in available for item in transformation.input_fields):
                raise ValueError("transformation references an unavailable field")
            if (
                transformation.output_field in available
                or transformation.output_field in outputs
            ):
                raise ValueError("transformation outputs must be unique")
            outputs.add(transformation.output_field)
            available.add(transformation.output_field)
        return self


class AlphaEquationAssertion(StrictModel):
    expression: str = Field(min_length=1, max_length=4000)
    meaning: str = Field(min_length=10, max_length=4000)
    source_object_id: uuid.UUID
    source_content_digest: str = Field(pattern=_DIGEST)
    source_excerpt: str = Field(min_length=1, max_length=4000)
    verification: Literal[
        "source_replayed",
        "deterministically_verified",
        "independently_verified",
        "pending_independent_verification",
    ]
    verification_receipt_digest: str | None = Field(default=None, pattern=_DIGEST)

    @model_validator(mode="after")
    def verification_evidence(self):
        if (
            self.verification
            in {
                "deterministically_verified",
                "independently_verified",
            }
            and self.verification_receipt_digest is None
        ):
            raise ValueError(
                "verified equations require an immutable verification receipt"
            )
        return self


class AlphaPredictiveCandidate(StrictModel):
    candidate_key: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,179}$")
    title: str = Field(min_length=10, max_length=300)
    domain_key: str = Field(pattern=r"^[a-z][a-z0-9-]*$", max_length=100)
    cluster_key: str = Field(pattern=r"^[a-z][a-z0-9-]*$", max_length=100)
    question: str = Field(min_length=20, max_length=2000)
    predictor: str = Field(min_length=3, max_length=1000)
    target: str = Field(min_length=3, max_length=300)
    horizon: str = Field(min_length=2, max_length=100)
    causal_timing: str = Field(min_length=20, max_length=2000)
    null_hypothesis: str = Field(min_length=20, max_length=2000)
    predicted_direction: Literal["positive", "negative", "nonlinear", "conditional"]
    mechanism: str = Field(min_length=20, max_length=4000)
    rival_explanations: list[str] = Field(min_length=1, max_length=10)
    falsification_criteria: list[str] = Field(min_length=1, max_length=20)
    features: list[str] = Field(min_length=1, max_length=50)
    parameter_budget: AlphaDiscoveryParameterBudget
    data: AlphaDiscoveryDataRequirement
    evidence_object_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    evidence_digests: list[str] = Field(min_length=1, max_length=20)
    equations: list[AlphaEquationAssertion] = Field(default_factory=list, max_length=20)
    expected_information_gain: float = Field(ge=0, le=1)
    feasibility: float = Field(ge=0, le=1)
    reusable_hypothesis_id: str | None = Field(
        default=None, pattern=_KEY, max_length=180
    )

    @model_validator(mode="after")
    def evidence_pairs(self):
        if len(self.evidence_object_ids) != len(self.evidence_digests):
            raise ValueError("evidence IDs and digests must be paired")
        return self


class AlphaResearchMandateResponse(StrictModel):
    id: uuid.UUID
    mandate_key: str
    version: str
    objective: str
    specification: dict
    budget: dict
    mandate_digest: str
    status: str
    cycle_count: int
    hypothesis_count: int
    trial_count: int
    created_by: str
    approved_by: str | None
    created_at: datetime
    valid_from: datetime
    valid_until: datetime
    approved_at: datetime | None
    heartbeat_at: datetime


class AlphaDiscoveryOverview(StrictModel):
    generated_at: datetime
    mandates: list[dict]
    cycles: list[dict]
    founder_ideas: list[dict]
    throughput: dict[str, int]
    stalls: list[dict]
    agents: list[dict]
    claim_boundary: str
