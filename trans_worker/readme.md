# ASR Transcription Worker

GPU/CPU Dockerized speech-to-text worker using Redis for queueing and batching.

## Prerequisites

- Docker and Docker Compose v2
- Redis exposed via Compose (mapped to host `6380` by default)
- For GPU runs (optional):
  - NVIDIA driver installed on the host (e.g., 535-server or newer)
  - NVIDIA Container Toolkit configured for Docker


## GPU Setup (Ubuntu quick refs)

- check
```bash
nvidia-smi
```
Install Docker + Compose and add your user:
```bash
sudo apt update
sudo apt install -y docker.io docker-compose-plugin
sudo systemctl enable --now docker
sudo usermod -aG docker $USER
# log out and back in (or `newgrp docker`)
```

Install NVIDIA driver (example):
```bash
sudo apt update
sudo apt install -y nvidia-driver-535-server
```

Install NVIDIA Container Toolkit:
```bash
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
 | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg

curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
 | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
 | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list > /dev/null

sudo apt update
sudo apt install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

```bash
sudo reboot
```

## Notes

- To run the worker interactively with GPUs:
  ```bash
  docker compose run --gpus all asr_worker
  ```
- Ensure your user is in the `docker` group to avoid `sudo`.


## Quick Start

Choose GPU or CPU mode.

- GPU:
  ```bash
  docker compose -f docker-compose-gpu.yml up -d --build
  ```

- CPU:
  ```bash
  docker compose -f docker-compose-cpu.yml up -d --build
  ```

View logs:
```bash
docker compose -f docker-compose-gpu.yml logs -f asr_worker
# or for CPU compose file
docker compose -f docker-compose-cpu.yml logs -f asr_worker
```

## Cohere Transcribe 2 Nano on CUDA

In `trans_worker/.env`, select Nano in the existing GPU worker.

```dotenv
ASR_BACKEND=cohere
ASR_MODEL=CohereLabs/cohere-transcribe-2.0-nano
ASR_DEVICE=cuda
CUDA_VISIBLE_DEVICES=0
ASR_MAX_BATCH=4
LOG_LEVEL=INFO
```

Run these commands from `trans_worker` on the GPU server.

```bash
nvidia-smi
docker compose -f docker-compose-gpu.yml build asr_worker
docker compose -f docker-compose-gpu.yml run --rm --no-deps asr_worker \
  python3 -c 'import os; from app.cohere_asr import CohereASR; CohereASR(os.environ["ASR_MODEL"], "cuda")'
docker compose -f docker-compose-gpu.yml up -d --no-deps asr_worker
docker compose -f docker-compose-gpu.yml logs -f asr_worker
```

The preload checks GPU access and downloads the open weights to the `asr_model_cache` volume. The Cohere image uses PyTorch CUDA 12.8. Nano uses English verbatim transcription, which keeps fillers and repetitions. Look for `ASR ready model=CohereLabs/cohere-transcribe-2.0-nano backend=cohere device=cuda`, then check `asr_ms` in the Bugsy app logs.

Use the existing ASR Compose project so the command replaces its worker. On a first deployment, start Redis with `docker compose -f docker-compose-gpu.yml up -d redis` before starting the worker.

To return to Parakeet, set `ASR_BACKEND=nemo` and restore your previous `ASR_MODEL`, device, and batch settings. Use the Compose file that matches your device.

## Ports and Services

- Redis: `localhost:6380` (host) → `6379` (container)
- The `asr_worker` does not expose an HTTP port.

## Configuration (.env)

Edit `.env` to adjust behavior:

- ASR_DEVICE: `cpu` or `cuda` (default `cuda` in sample)
- CUDA_VISIBLE_DEVICES: GPU index list when using CUDA (e.g., `0`)
- ASR_BACKEND: model runtime (`nemo` by default, or `cohere` with the GPU Compose file)
- ASR_MODEL: model name (e.g., `nvidia/parakeet-tdt-0.6b-v2`)
- ASR_MAX_BATCH / ASR_MAX_WAIT_MS / ASR_MAX_AUDIO_SEC: batching controls
- REDIS_HOST / REDIS_PORT: defaults to `redis:6379` in code, but Docker Compose overrides this to `asr_redis:6379` to avoid shared-network hostname collisions.
- ASR_STREAM_KEY / ASR_GROUP / ASR_CONSUMER: Redis Streams settings
- LOG_LEVEL: logging level (e.g., `INFO`)

## Verify

```bash
docker compose -f docker-compose-gpu.yml ps
docker compose -f docker-compose-gpu.yml logs -f redis
```

Optionally test Redis locally:
```bash
redis-cli -p 6380 ping   # should return PONG
```


# SSH KEYS

```bash
ls ~/.ssh

cat ~/.ssh/id_ed25519.pub

cat ~/.ssh/id_rsa.pub


ssh-keygen -t ed25519 -C "your_email@example.com"
ssh-keygen -t rsa -b 4096 -C "your_email@example.com"

```

# Clear docker

```bash

docker system prune -a --volumes -f

```


# create env

	•	CTRL + O → Enter
	•	CTRL + X

```bash
nano .env

cat .env

```


```bash
docker network create bugsy_net
```
