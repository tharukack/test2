# Intent Recognition Evaluation

This evaluator measures Bugsy's text intent recognition accuracy using the real OpenAI-backed clean/classification path:

```python
LLMService.clean_transcription()
```

It does not require Redis, ASR, Docker, or the main server to be running.

## Environment

By default, the script loads:

```text
main_server/.env
```

Required values:

```text
OPEN_AI_KEY=...
OPEN_AI_MODEL=...
```

The API key is never written to reports. Reports only record whether a key was provided.

Use a different env file:

```bash
python main_server/tests/evaluation/intent_recognition/evaluate_intents.py \
  --env-file /path/to/.env
```

## Install

From the repository root:

```bash
python -m pip install -r main_server/tests/evaluation/intent_recognition/requirements-eval.txt
```

## Run

Evaluate the full CSV:

```bash
python main_server/tests/evaluation/intent_recognition/evaluate_intents.py
```

Smoke test:

```bash
python main_server/tests/evaluation/intent_recognition/evaluate_intents.py \
  --limit 10
```

Run with more concurrency:

```bash
python main_server/tests/evaluation/intent_recognition/evaluate_intents.py \
  --limit 100 \
  --concurrency 5
```

Use a custom golden dataset:

```bash
python main_server/tests/evaluation/intent_recognition/evaluate_intents.py \
  --input-csv /path/to/intent_test_set.csv
```

## Dataset Format

The golden dataset is:

```text
main_server/tests/evaluation/intent_recognition/intent_test_set.csv
```

The committed dataset contains 893 unique conversational utterances covering every current Bugsy intent/category/subcategory path, with both short and long sentence forms. It includes 843 single-intent rows and 50 multi-intent rows.

Regenerate it from the deterministic generator:

```bash
python main_server/tests/evaluation/intent_recognition/generate_intent_test_set.py
```

Required columns:

```csv
sample_id,text,expected_intent,expected_category,expected_subcategory,expected_paths,tags
```

For single-intent rows, fill:

```csv
expected_intent,expected_category,expected_subcategory
```

For multi-intent rows, leave those fields blank and fill `expected_paths`:

```text
INFORM_INTENT|SYMPTOM_INFORM|DIZZY;COMMAND_INTENT|MANUAL_RECORDING_CMD|
```

Blank subcategory is valid and must still include the final pipe in `expected_paths`.

## Outputs

Each run writes:

```text
main_server/tests/evaluation/intent_recognition/results/
  intent_eval_<run_id>_config.json
  intent_eval_<run_id>_samples.csv
  intent_eval_<run_id>_summary.csv
  intent_eval_<run_id>_confusion_matrix.csv
  intent_eval_<run_id>_report.md
  intent_eval_<run_id>.zip
```

## Metrics

- Primary exact path accuracy
- Multi-intent path-set accuracy
- Top-level intent accuracy
- Category accuracy
- Subcategory accuracy
- Failure rate
- P50/P95/max latency
- Confusion matrix by primary expected/predicted path

Acceptance targets from `EVALUATION_PLAN.md`:

| Metric | Target |
| --- | ---: |
| Primary exact path accuracy | >= 95% |
| Stretch goal | >= 98% |
| Failed classification rate | < 1% |
