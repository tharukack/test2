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

The interactive run asks for:

```text
Number of audio samples to evaluate:
Optional runtime limit in minutes, blank for no limit:
Optional Hugging Face token, blank to skip:
```

Non-interactive:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --runtime-minutes 60 \
  --redis-host localhost \
  --redis-port 6380
```

By default, audio longer than 5 seconds is split into 5-second mono 16 kHz PCM16 chunks, matching the mobile-to-ASR chunk shape. The final chunk is sent with `is_final=1`, and `latency_ms` is measured from the moment that final chunk is sent until the final ASR transcript is received.

Chunking options:

```bash
# Default: 5-second chunks
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py --limit 200

# Disable chunking and send each sample as one chunk
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py --limit 200 --chunk-seconds 0

# Sleep between chunks to mimic live recording timing
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py --limit 200 --real-time-chunks
```

If Hugging Face rate limits downloads, provide a token either as an environment variable:

```bash
export HF_TOKEN="your_huggingface_token"
```

or as a CLI option:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --hf-token "your_huggingface_token"
```

The token value is not written to result files; reports only record whether a token was provided.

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
