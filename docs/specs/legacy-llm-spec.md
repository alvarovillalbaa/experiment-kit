# Legacy LLM spec field contract

Use `validate_spec(spec)` or `experiment-kit SPEC.json --profile llm`.
The API returns a list of issues and can report several bad fields in one
pass. The CLI reports invalid fields on stderr and returns exit status 1.
Read and JSON parse errors in the standalone command return status 2.
Use `--profile record` for small common records with a `schema_version`.

| Field | Expected shape |
| --- | --- |
| `experiment_id`, `provider` | Nonblank strings |
| `stage` | One of `pretrain`, `midtrain`, `sft`, `dpo`, `grpo`, `distill`, `eval`, `serve`, `data`, `scheduler` |
| `model` | Object with nonblank `architecture` and positive integer `parameters` |
| `resources` | Object with positive integers `nodes` and `gpus`, and finite numeric `utilization` in `(0, 1]` |
| `data` | Object with nonblank `train_manifest`, `val_manifest` and `tokenizer` strings |
| `checkpointing` | Object with positive integer `interval_steps` and nonblank `output_uri` |
| `logging` | Object. The object can be empty. `metrics_uri` and `public_report` must be nonblank strings when supplied. |
| `budget` | Object with finite non-negative numeric `hard_cap_usd` |
| `gates` | Nonempty list with a nonblank string for each gate label |
| `training` | Optional object. A nonempty object requires positive integers `tokens_target` and `sequence_length`. `global_batch_tokens` must be a positive integer when supplied. |

Booleans are excluded from number and integer fields. The profile tolerates
additional keys so downstream owners can attach their own declarations.
Artifact references accept local paths and opaque text identifiers. The
validator checks the strings without opening their locations. Gate labels
are declarations. A label such as `checkpoint_resumes` needs separate
replay evidence.

For a `serve` spec, an empty `training` object can be valid metadata. A
training cost estimator has different input requirements, including a supported
stage, a token target, and a GPU-price assumption. The budget value annotates
the experiment plan. Budget enforcement belongs to the consumer responsible
for that decision.

[Theory](../references/theory.md) · [Field-by-field unit tests](../../tests/unit/test_legacy_spec.py)
