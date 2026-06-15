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

Default local-source mix:

- 40% Common Voice
- 30% Kaggle medical speech
- 30% L2Arctic accented English

Dry run without Redis:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 10 \
  --dry-run
```

## Manual Dataset Downloads

If you download datasets manually and upload them through OneDrive, extract them under:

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
  fleurs/
    manifest.jsonl
    audio/
      *.wav
  english_dialects/
    *.csv
    audio/
      *.wav
  L2Arctic/
    data/
      scripted-00000-of-00001.parquet
      spontaneous-00000-of-00001.parquet
```

Supported manifest formats are CSV, TSV, JSONL, and Hugging Face-style Parquet audio files. The script looks for transcript columns such as `sentence`, `text`, `transcription`, `transcript`, `phrase`, or `prompt`, and audio path columns such as `path`, `audio_path`, `audio_filepath`, `file`, `filename`, `clip_path`, or `recording_path`.

Download sources:

- Mozilla Common Voice: https://commonvoice.mozilla.org/en/datasets
- Common Voice v24 English en-AU subset: https://mozilladatacollective.com/datasets/cmko7havo02f5nw07rbwwhowe
- Medical Speech, Transcription, and Intent: https://www.kaggle.com/datasets/paultimothymooney/medical-speech-transcription-and-intent
- L2Arctic accented English: https://huggingface.co/datasets/KoelLabs/L2Arctic
- FLEURS: https://huggingface.co/datasets/google/fleurs
- Hugging Face medical mirror: https://huggingface.co/datasets/Hani89/medical_asr_recording_dataset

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

Run using only manually downloaded data:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --local-only
```

Use a different extracted dataset root:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --local-data-root /path/to/extracted/asr_eval_datasets \
  --local-only
```

If you upload a `.tar.gz` or `.zip` dataset archive to OneDrive, provide the share link at runtime:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --sources common_voice \
  --local-only \
  --onedrive-url "https://your-onedrive-share-link"
```

Or set an environment variable:

```bash
export ASR_EVAL_ONEDRIVE_URL="https://your-onedrive-share-link"

python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --sources common_voice \
  --local-only
```

The archive is downloaded and extracted into:

```text
main_server/tests/evaluation/transcription_accuracy/datasets/
```

The actual OneDrive URL is not written to result files. Reports only record whether a OneDrive URL was provided.

You can also pass several OneDrive archive links in one run as a comma-separated list:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --sources common_voice,medical,l2_arctic \
  --local-only \
  --onedrive-url "https://commonvoice-link,https://medical-link,https://l2arctic-link"
```

For the current public HeartBug SharePoint archives, the links are built into the script:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --sources common_voice,medical,l2_arctic \
  --local-only \
  --use-heartbug-onedrive-links
```

With `--sources default`, the same three archives are used by default: Common Voice, medical speech, and L2Arctic.

For the Kaggle medical archive shown by macOS as `archive.zip`, keep the extracted structure as-is or provide the OneDrive link directly:

```bash
python main_server/tests/evaluation/transcription_accuracy/evaluate_public_asr.py \
  --limit 200 \
  --sources medical \
  --local-only \
  --onedrive-url "https://your-medical-archive-onedrive-link"
```

If you want all three datasets in one OneDrive archive, combine them into one `.zip`/`.tar.gz` with this shape:

```text
datasets_bundle/
  commonvoice-v24_en-AU/
    commonvoice-v24_en-AU.csv
    audio_files/
  archive/
    medical speech transcription and intent/
      Medical Speech, Transcription, and Intent/
        overview-of-recordings.csv
        recordings/
  L2Arctic/
    data/
      scripted-00000-of-00001.parquet
      spontaneous-00000-of-00001.parquet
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
