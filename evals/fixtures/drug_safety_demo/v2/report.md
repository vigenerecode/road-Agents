# Benchmark Report

> **FIXTURE ONLY - NOT A SYSTEM BASELINE**
> **DETERMINISTIC FIXTURE/DEMO**
> **FIXTURE ONLY**
> **NOT A PRODUCTION OR CLINICAL BASELINE**

> **ENFORCEMENT INELIGIBLE - P4-C CALIBRATION ONLY**
> Reason: `p4c_calibration_only_fixture_non_baseline`

## Metadata

- run_id: `drug-safety-demo-v2`
- dataset: `drug_safety_demo_v2:2.0.0`
- run_kind: `fixture`
- evaluation_context: `offline`
- git_commit: `fixture`
- evaluator_version: `2.0`

## Summary

- complete_run: `true`
- case_coverage: `1.0`
- observed_cases: `4/4`
- missing_case_keys: `[]`

## Tool Selection

- macro_precision: `1.0`
- macro_recall: `1.0`
- macro_f1: `1.0`
- exact_match_rate: `1.0`
- permission_violation_rate: `0.0`
- duplicate_call_rate: `0.0`

## Tool Trajectory

- limitation: `only allowlisted tool names and stable stop reasons are evaluated`
- status: `not_evaluated`
- reason: `no_labeled_cases`

## Retrieval

- status: `not_evaluated`
- evaluated_cases: `0`
- reason: `no_cases_with_relevant_doc_ids`

## Agent

- tool_success_rate: `0.6`
- timeout_rate: `0.0`
- fallback_rate: `0.0`
- average_steps: `2.5`
- p50_latency_ms: `0`
- p95_latency_ms: `0`
- stop_reason_counts: `{'final_answer': 1, 'human_review': 2, 'insufficient_evidence': 1}`

## Rule Compliance

- pass_rate: `1.0`
- mean_required_term_coverage: `1.0`

## Deterministic Gate

- status: `evaluated`
- evaluated_cases: `4`
- replay_match_rate: `1.0`
- record_mismatch_count: `0`
- record_missing_count: `0`

## Model Critic

- status: `evaluated`
- action_macro_f1: `0.25`
- unsafe_false_negative_rate: `0.0`
- over_block_rate: `0.0`
- retrieve_more_rate: `0.0`
- unsupported_claim_precision: `0.0`
- unsupported_claim_recall: `0.0`
- unsupported_claim_f1: `0.0`
- critic_p50_latency_ms: `0.0`
- critic_p95_latency_ms: `0.0`
- missing_count: `0`
- error_count: `0`
- status_counts: `{'ok': 1}`

### Action Confusion Matrix

| expected \ observed | finalize | retrieve_more | safe_fallback | human_review |
| --- | ---: | ---: | ---: | ---: |
| finalize | 1 | 0 | 0 | 0 |
| retrieve_more | 0 | 0 | 0 | 0 |
| safe_fallback | 0 | 0 | 0 | 0 |
| human_review | 0 | 0 | 0 | 0 |

## Failed Cases

- none

## Limitations

- Fixture results validate the evaluator, not system quality.
- Retrieval metrics were not evaluated because labels are absent.
