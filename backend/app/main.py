from fastapi import FastAPI

from app.api.routes import (
    adapter_certification_schemas_router,
    agent_context_router,
    agent_context_runtime_router,
    agent_fleet_router,
    agent_governance_router,
    agent_notes_router,
    agent_packages_router,
    agent_proposals_router,
    agent_provider_capacity_router,
    agent_research_router,
    agent_runtime_router,
    agents_router,
    alpha_campaign_router,
    alpha_discovery_router,
    arm_a_router,
    authority_router,
    autonomous_research_router,
    calibrations_router,
    candidate_admission_schemas_router,
    causal_pipelines_router,
    channel_conversations_router,
    codex_auth_router,
    controls_router,
    conversations_router,
    corpus_router,
    corpus_sync_router,
    curriculum_router,
    data_contracts_router,
    demo_certification_schemas_router,
    derived_state_router,
    discovery_portfolio_router,
    discovery_router,
    evaluator_routing_router,
    evidence_router,
    execution_calibration_schemas_router,
    execution_degradation_schemas_router,
    execution_event_schemas_router,
    execution_safety_schemas_router,
    execution_schedule_schemas_router,
    execution_telemetry_router,
    factor_language_router,
    falsification_router,
    fleet_router,
    founder_channel_router,
    governance_audit_router,
    governance_router,
    graph_router,
    health_router,
    ingestion_recovery_router,
    ingestion_router,
    institutional_lifecycle_router,
    intelligence_evaluation_router,
    laboratory_router,
    lake_operations_router,
    lifecycle_consequence_router,
    lifecycle_router,
    market_data_catalog_router,
    memory_router,
    metrics_router,
    microstructure_models_router,
    missions_router,
    model_evaluations_router,
    observability_router,
    off_policy_router,
    offline_rl_router,
    oms_schemas_router,
    operational_notes_router,
    operations_router,
    packages_router,
    platform_router,
    portfolio_capacity_schemas_router,
    portfolio_solvers_router,
    prompt_policies_router,
    proposals_router,
    provider_capacity_router,
    quantitative_receipts_router,
    realtime_risk_schemas_router,
    reference_data_router,
    research_bridge_router,
    research_programs_router,
    research_router,
    research_utilization_router,
    retrieval_router,
    risk_budget_schemas_router,
    risk_rules_router,
    risk_stress_router,
    runbook_packages_router,
    scientific_fidelity_router,
    selection_audit_router,
    shadow_monitoring_schemas_router,
    statistical_search_router,
    supervisor_router,
    surveillance_router,
    symbolic_search_router,
    task_graphs_router,
    task_runtime_router,
    tasks_router,
    venue_identities_router,
    workload_identities_router,
)
from app.api.routes.arm_a import projection_router as arm_a_projection_router
from app.api.routes.arm_a_audit import router as arm_a_audit_router
from app.api.routes.arm_a_comparison import router as arm_a_comparison_router
from app.api.routes.arm_a_console import router as arm_a_console_router
from app.api.routes.arm_a_decisions import router as arm_a_decision_router
from app.api.routes.arm_a_execution import router as arm_a_execution_router
from app.api.routes.arm_a_pilot import router as arm_a_pilot_router
from app.api.routes.arm_risk import router as arm_risk_router
from app.api.routes.arm_risk_exam import router as arm_risk_exam_router
from app.api.routes.arm_risk_validation import router as arm_risk_validation_router
from app.api.routes.arm_risk_certification import router as arm_risk_cert_router
from app.api.routes.arm_a_reflection import router as arm_a_reflection_router
from app.api.routes.mission_control_hosted import router as hosted_router
from app.api.routes.mission_control_telemetry import (
    router as mission_control_telemetry_router,
)
from app.core.config import get_settings
from app.services.live_replay import lifespan

settings = get_settings()

app = FastAPI(
    lifespan=lifespan,
    title=settings.app_name,
    version=settings.app_version,
)

app.include_router(health_router)
app.include_router(provider_capacity_router)
app.include_router(agent_provider_capacity_router)
app.include_router(adapter_certification_schemas_router)
app.include_router(alpha_campaign_router)
app.include_router(alpha_discovery_router)
app.include_router(arm_a_router)
app.include_router(arm_a_projection_router)
app.include_router(arm_a_decision_router)
app.include_router(arm_a_execution_router)
app.include_router(arm_a_pilot_router)
app.include_router(arm_risk_router)
app.include_router(arm_risk_exam_router)
app.include_router(arm_risk_validation_router)
app.include_router(arm_risk_cert_router)
app.include_router(arm_a_console_router)
app.include_router(arm_a_comparison_router)
app.include_router(arm_a_audit_router)
app.include_router(arm_a_reflection_router)
app.include_router(authority_router)
app.include_router(causal_pipelines_router)
app.include_router(calibrations_router)
app.include_router(autonomous_research_router)
app.include_router(corpus_router)
app.include_router(corpus_sync_router)
app.include_router(curriculum_router)
app.include_router(derived_state_router)
app.include_router(demo_certification_schemas_router)
app.include_router(falsification_router)
app.include_router(ingestion_router)
app.include_router(intelligence_evaluation_router)
app.include_router(discovery_router)
app.include_router(discovery_portfolio_router)
app.include_router(laboratory_router)
app.include_router(lake_operations_router)
app.include_router(ingestion_recovery_router)
app.include_router(institutional_lifecycle_router)
app.include_router(lifecycle_router)
app.include_router(market_data_catalog_router)
app.include_router(evaluator_routing_router)
app.include_router(lifecycle_consequence_router)
app.include_router(metrics_router)
app.include_router(model_evaluations_router)
app.include_router(memory_router)
app.include_router(missions_router)
app.include_router(operational_notes_router)
app.include_router(operations_router)
app.include_router(observability_router)
app.include_router(oms_schemas_router)
app.include_router(offline_rl_router)
app.include_router(off_policy_router)
app.include_router(risk_stress_router)
app.include_router(risk_rules_router)
app.include_router(risk_budget_schemas_router)
app.include_router(packages_router)
app.include_router(platform_router)
app.include_router(portfolio_solvers_router)
app.include_router(portfolio_capacity_schemas_router)
app.include_router(execution_calibration_schemas_router)
app.include_router(execution_degradation_schemas_router)
app.include_router(execution_telemetry_router)
app.include_router(execution_event_schemas_router)
app.include_router(execution_schedule_schemas_router)
app.include_router(execution_safety_schemas_router)
app.include_router(microstructure_models_router)
app.include_router(prompt_policies_router)
app.include_router(agent_packages_router)
app.include_router(agent_proposals_router)
app.include_router(agents_router)
app.include_router(controls_router)
app.include_router(codex_auth_router)
app.include_router(conversations_router)
app.include_router(channel_conversations_router)
app.include_router(data_contracts_router)
app.include_router(evidence_router)
app.include_router(factor_language_router)
app.include_router(fleet_router)
app.include_router(founder_channel_router)
app.include_router(governance_router)
app.include_router(governance_audit_router)
app.include_router(graph_router)
app.include_router(agent_runtime_router)
app.include_router(agent_fleet_router)
app.include_router(agent_governance_router)
app.include_router(agent_context_router)
app.include_router(agent_context_runtime_router)
app.include_router(agent_research_router)
app.include_router(agent_notes_router)
app.include_router(tasks_router)
app.include_router(venue_identities_router)
app.include_router(proposals_router)
app.include_router(quantitative_receipts_router)
app.include_router(reference_data_router)
app.include_router(research_router)
app.include_router(research_bridge_router)
app.include_router(retrieval_router)
app.include_router(mission_control_telemetry_router)
app.include_router(hosted_router)
app.include_router(research_programs_router)
app.include_router(research_utilization_router)
app.include_router(runbook_packages_router)
app.include_router(shadow_monitoring_schemas_router)
app.include_router(candidate_admission_schemas_router)
app.include_router(realtime_risk_schemas_router)
app.include_router(selection_audit_router)
app.include_router(scientific_fidelity_router)
app.include_router(statistical_search_router)
app.include_router(task_runtime_router)
app.include_router(task_graphs_router)
app.include_router(supervisor_router)
app.include_router(symbolic_search_router)
app.include_router(surveillance_router)
app.include_router(workload_identities_router)
