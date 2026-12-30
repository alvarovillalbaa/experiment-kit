"""T1: field-by-field contracts for the legacy LLM spec profile."""

from copy import deepcopy
import unittest

from experiment_kit import validate_spec


def spec_fixture():
    return {
        "experiment_id": "fixture/v1",
        "stage": "pretrain",
        "provider": "authored",
        "model": {"architecture": "decoder-only", "parameters": 100},
        "resources": {"nodes": 1, "gpus": 2, "utilization": 0.5},
        "data": {"train_manifest": "in/train.jsonl", "val_manifest": "fixture:val",
                 "tokenizer": "fixture:tokenizer"},
        "checkpointing": {"interval_steps": 4, "output_uri": "out/ckpt"},
        "logging": {"metrics_uri": "out/metrics", "public_report": "out/report.md"},
        "training": {"tokens_target": 60, "sequence_length": 4, "global_batch_tokens": 16},
        "budget": {"hard_cap_usd": 1},
        "gates": ["loss_decreases", "checkpoint_resumes"],
    }


class LegacySpecTests(unittest.TestCase):
    def test_all_known_stages_and_extension_fields_are_retained(self):
        for stage in ("pretrain", "midtrain", "sft", "dpo", "grpo", "distill", "eval",
                      "serve", "data", "scheduler"):
            with self.subTest(stage=stage):
                spec = {**spec_fixture(), "stage": stage, "extra": {"card": "note"}}
                spec["logging"]["extended"] = {"tags": ["a", "b"]}
                before = deepcopy(spec)
                self.assertEqual(validate_spec(spec), [])
                self.assertEqual(spec, before)

    def test_each_required_section_is_detected_when_absent(self):
        for key in set(spec_fixture()) - {"training"}:
            with self.subTest(key=key):
                spec = spec_fixture()
                del spec[key]
                self.assertIn(f"missing top-level key: {key}", validate_spec(spec))

    def test_each_object_section_rejects_malformed_values(self):
        for section in ("model", "resources", "data", "checkpointing", "logging", "training", "budget"):
            for value in (None, False, 1, "text", [], ["tag"]):
                with self.subTest(section=section, value=value):
                    spec = {**spec_fixture(), section: value}
                    message = f"{section} must be an object"
                    if section == "training":
                        message += " when present"
                    self.assertEqual(validate_spec(spec), [message])

    def test_reference_and_metadata_fields_reject_nontext_and_blank_values(self):
        fields = {"model": ("architecture",), "data": ("train_manifest", "val_manifest", "tokenizer"),
                  "checkpointing": ("output_uri",), "logging": ("metrics_uri", "public_report")}
        for section, keys in fields.items():
            for key in keys:
                for value in (None, False, True, 12, 0.25, [], ["ref"], {"uri": "ref"}, "", " \t\n"):
                    with self.subTest(field=f"{section}.{key}", value=value):
                        spec = spec_fixture()
                        spec[section][key] = value
                        self.assertEqual(validate_spec(spec), [f"{section}.{key} must be a non-empty string"])
                spec = spec_fixture()
                del spec[section][key]
                self.assertEqual(validate_spec(spec), [] if section == "logging" else [f"{section}.{key} is required"])

    def test_gate_cases_preserve_item_order_and_report_each_invalid_index(self):
        self.assertEqual(validate_spec({**spec_fixture(), "gates": ["good", {}, True, " ", 1]}),
                         [f"gates[{index}] must be a non-empty string" for index in (1, 2, 3, 4)])
        for value in (None, {}, "gate", [], 4, True, ("one",)):
            with self.subTest(value=value):
                self.assertEqual(validate_spec({**spec_fixture(), "gates": value}), ["gates must be a non-empty list"])

    def test_training_and_logging_keep_the_existing_optional_annotations(self):
        spec = spec_fixture()
        spec["logging"] = {}
        del spec["training"]
        self.assertEqual(validate_spec(spec), [])
        spec["training"] = {}
        self.assertEqual(validate_spec(spec), [])
        spec["training"] = {"tokens_target": 1, "sequence_length": 1}
        self.assertEqual(validate_spec(spec), [])
        for value in (None, True, False, 0, -1, 1.5, "4", {}):
            with self.subTest(value=value):
                spec["training"]["global_batch_tokens"] = value
                self.assertEqual(validate_spec(spec), ["training.global_batch_tokens must be a positive integer"])

    def test_independent_failures_keep_their_paths(self):
        spec = spec_fixture()
        spec["model"]["architecture"] = None
        spec["data"]["val_manifest"] = []
        spec["checkpointing"]["output_uri"] = True
        spec["logging"] = None
        spec["budget"]["hard_cap_usd"] = -1
        spec["gates"].append({})
        self.assertEqual(validate_spec(spec), [
            "model.architecture must be a non-empty string",
            "data.val_manifest must be a non-empty string",
            "checkpointing.output_uri must be a non-empty string",
            "logging must be an object",
            "budget.hard_cap_usd must be a non-negative number",
            "gates[2] must be a non-empty string",
        ])
