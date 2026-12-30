"""Validation helpers for experiment specs."""

from __future__ import annotations

import math
from typing import Any


VALID_STAGES = {
    "pretrain",
    "midtrain",
    "sft",
    "dpo",
    "grpo",
    "distill",
    "eval",
    "serve",
    "data",
    "scheduler",
}

REQUIRED_TOP_LEVEL = {
    "experiment_id",
    "stage",
    "provider",
    "model",
    "resources",
    "data",
    "checkpointing",
    "logging",
    "budget",
    "gates",
}


def validate_spec(spec: Any) -> list[str]:
    if not isinstance(spec, dict):
        return ["spec must be an object"]
    issues: list[str] = []

    missing = sorted(REQUIRED_TOP_LEVEL - spec.keys())
    for key in missing:
        issues.append(f"missing top-level key: {key}")

    stage = spec.get("stage")
    if "stage" in spec and (not isinstance(stage, str) or stage not in VALID_STAGES):
        issues.append(f"invalid stage: {stage}")

    experiment_id = spec.get("experiment_id")
    if not _nonempty_text(experiment_id):
        issues.append("experiment_id must be a non-empty string")

    provider = spec.get("provider")
    if not _nonempty_text(provider):
        issues.append("provider must be a non-empty string")

    model = spec.get("model", {})
    if not isinstance(model, dict):
        issues.append("model must be an object")
    else:
        _positive_int(model, "parameters", "model", issues)
        _required_text(model, "architecture", "model", issues)

    resources = spec.get("resources", {})
    if not isinstance(resources, dict):
        issues.append("resources must be an object")
    else:
        _positive_int(resources, "gpus", "resources", issues)
        _positive_int(resources, "nodes", "resources", issues)
        _positive_float(resources, "utilization", "resources", issues)
        utilization = resources.get("utilization")
        if type(utilization) in (int, float) and utilization > 1:
            issues.append("resources.utilization must not exceed 1")

    data = spec.get("data", {})
    if not isinstance(data, dict):
        issues.append("data must be an object")
    else:
        for key in ("train_manifest", "val_manifest", "tokenizer"):
            _required_text(data, key, "data", issues)

    checkpointing = spec.get("checkpointing", {})
    if not isinstance(checkpointing, dict):
        issues.append("checkpointing must be an object")
    else:
        _positive_int(checkpointing, "interval_steps", "checkpointing", issues)
        _required_text(checkpointing, "output_uri", "checkpointing", issues)

    logging = spec.get("logging", {})
    if not isinstance(logging, dict):
        issues.append("logging must be an object")
    else:
        for key in ("metrics_uri", "public_report"):
            if key in logging:
                _required_text(logging, key, "logging", issues)

    training = spec.get("training", {})
    if not isinstance(training, dict):
        issues.append("training must be an object when present")
    elif training:
        for key in ("tokens_target", "sequence_length"):
            _positive_int(training, key, "training", issues)
        if "global_batch_tokens" in training:
            _positive_int(training, "global_batch_tokens", "training", issues)

    budget = spec.get("budget", {})
    if not isinstance(budget, dict):
        issues.append("budget must be an object")
    else:
        _non_negative_float(budget, "hard_cap_usd", "budget", issues)

    gates = spec.get("gates", [])
    if not isinstance(gates, list) or not gates:
        issues.append("gates must be a non-empty list")
    else:
        for index, gate in enumerate(gates):
            if not _nonempty_text(gate):
                issues.append(f"gates[{index}] must be a non-empty string")

    return issues


def _nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _required_text(obj: dict[str, Any], key: str, path: str, issues: list[str]) -> None:
    if key not in obj:
        issues.append(f"{path}.{key} is required")
    elif not _nonempty_text(obj[key]):
        issues.append(f"{path}.{key} must be a non-empty string")


def _positive_int(obj: dict[str, Any], key: str, path: str, issues: list[str]) -> None:
    value = obj.get(key)
    if type(value) is not int or value <= 0:
        issues.append(f"{path}.{key} must be a positive integer")


def _positive_float(obj: dict[str, Any], key: str, path: str, issues: list[str]) -> None:
    value = obj.get(key)
    if type(value) not in (int, float) or value <= 0 or (type(value) is float and not math.isfinite(value)):
        issues.append(f"{path}.{key} must be a positive number")


def _non_negative_float(obj: dict[str, Any], key: str, path: str, issues: list[str]) -> None:
    value = obj.get(key)
    if type(value) not in (int, float) or value < 0 or (type(value) is float and not math.isfinite(value)):
        issues.append(f"{path}.{key} must be a non-negative number")
