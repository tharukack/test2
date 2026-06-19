# Public ASR Transcription Accuracy Evaluation

This evaluation sends public speech samples through the existing Redis ASR worker and writes CSV, Markdown, and zip outputs for reporting.

The evaluator uses only the provided HeartBug OneDrive dataset archives built into the script:

- Common Voice en-AU
- Kaggle Medical Speech
- L2Arctic

Hugging Face and Kaggle remote downloads are disabled for this evaluation path.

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

Default OneDrive source mix:

- 40% Common Voice
- 30% Kaggle medical speech
- 30% L2Arctic accented English

Dry run without Redis:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 10 \
  --dry-run
```

## Dataset Archives

The script downloads and extracts the provided OneDrive archives under:

```text
main_server/tests/evaluation/transcription_accuracy/datasets/
```

Recommended folder structure:

```text
datasets/
  common_voice/
    validated.tsv
    test.tsv
    dev.tsv
    clips/
      *.mp3
  common_voice_au/
    commonvoice-v24_en-AU.csv
    audios/
      *.mp3
  commonvoice-v24_en-AU/
    commonvoice-v24_en-AU.csv
    commonvoice-v24_en-AU-split.csv
    audio_files/
      *.mp3
  medical_speech/
    *.csv
    audio/
      *.wav
  archive/
    medical speech transcription and intent/
      Medical Speech, Transcription, and Intent/
        overview-of-recordings.csv
        recordings/
          train/
          test/
          validate/
  L2Arctic/
    data/
      scripted-00000-of-00001.parquet
      spontaneous-00000-of-00001.parquet
```

Supported manifest formats are CSV, TSV, JSONL, and Hugging Face-style Parquet audio files. The script looks for transcript columns such as `sentence`, `text`, `transcription`, `transcript`, `phrase`, or `prompt`, and audio path columns such as `path`, `audio_path`, `audio_filepath`, `file`, `filename`, `clip_path`, or `recording_path`.

Original source pages for reference:

- Mozilla Common Voice: https://commonvoice.mozilla.org/en/datasets
- Common Voice v24 English en-AU subset: https://mozilladatacollective.com/datasets/cmko7havo02f5nw07rbwwhowe
- Medical Speech, Transcription, and Intent: https://www.kaggle.com/datasets/paultimothymooney/medical-speech-transcription-and-intent
- L2Arctic accented English: https://huggingface.co/datasets/KoelLabs/L2Arctic

For your current three-zip setup, use:

```text
datasets/
  commonvoice-v24_en-AU/
    commonvoice-v24_en-AU.csv
    commonvoice-v24_en-AU-split.csv
    audio_files/
  archive/
    medical speech transcription and intent/
      Medical Speech, Transcription, and Intent/
        overview-of-recordings.csv
        recordings/
          train/
          test/
          validate/
  L2Arctic/
    data/
      scripted-00000-of-00001.parquet
      spontaneous-00000-of-00001.parquet
```

Run using the provided OneDrive data:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200
```

Use a different extraction root for the same provided archives:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --local-data-root /path/to/extracted/asr_eval_datasets
```

Custom OneDrive links are disabled. The evaluator always uses the provided HeartBug OneDrive links embedded in the script.

The archive is downloaded and extracted into:

```text
main_server/tests/evaluation/transcription_accuracy/datasets/
```

If the extracted dataset marker already exists, the script reuses the existing local extraction on reruns. Use this only when you intentionally want to redownload and re-extract the built-in archives:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --force-onedrive-download
```

With `--sources default`, the same three archives are used by default: Common Voice, medical speech, and L2Arctic.

For the Kaggle medical archive shown by macOS as `archive.zip`, keep the extracted structure as-is and run:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --sources medical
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



scp ubuntu@bugsy.staging.heartbug.com.au:/home/ubuntu/bugsy-mcp-server/main_server/tests/evaluation/transcription_accuracy/results/asr_eval_20260619_002524_report.md .

scp ubuntu@bugsy.staging.heartbug.com.au:/home/ubuntu/bugsy-mcp-server/main_server/tests/evaluation/transcription_accuracy/results/asr_eval_20260619_003844.zip .