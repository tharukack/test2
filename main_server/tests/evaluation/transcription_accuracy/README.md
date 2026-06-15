# Public ASR Transcription Accuracy Evaluation

This evaluation sends public speech samples through the existing Redis ASR worker and writes CSV, Markdown, and zip outputs for reporting.

## Install

From the repository root:

```bash
python -m pip install -r main_server/tests/evaluation/transcription_accuracy/requirements-eval.txt
```

## Start ASR Worker

In another terminal:

```bash
cd trans_worker
docker compose -f docker-compose-gpu.yml up -d --build
```

Use `docker-compose-cpu.yml` if GPU is unavailable.

## Run

Interactive:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py
```

Non-interactive:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --runtime-minutes 60 \
  --redis-host localhost \
  --redis-port 6380
```

Dry run without Redis:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 10 \
  --dry-run
```

## Common Voice

Preferred Common Voice options:

1. Pass an official local Common Voice export:
   ```bash
   python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
     --limit 200 \
     --common-voice-root /path/to/cv-corpus-en
   ```
2. Let the script use public Common Voice-compatible Hugging Face sources.
3. Enable the large Kaggle Common Voice fallback only when you accept the download size:
   ```bash
   python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
     --limit 200 \
     --enable-kaggle-common-voice
   ```

## Outputs

Each run writes files under:

```text
main_server/tests/evaluation/transcription_accuracy/results/
```

Generated files:

```text
asr_eval_<run_id>_config.json
asr_eval_<run_id>_manifest.csv
asr_eval_<run_id>_samples.csv
asr_eval_<run_id>_summary.csv
asr_eval_<run_id>_report.md
asr_eval_<run_id>.zip
```

Use the zip file when downloading results from a server.

## Notes

This is a public ASR benchmark. It is useful for evaluation evidence, but it is not a replacement for final UAT transcription sign-off using HeartBug/Bugsy mobile audio.
