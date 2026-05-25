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
  On macOS, this also starts the local LLM combiner with Transformers on CPU. It exposes the same internal Docker-network endpoint expected by `main_server`: `http://local_llm_combiner:8000/v1`.

View logs:
```bash
docker compose -f docker-compose-gpu.yml logs -f asr_worker
# or for CPU compose file
docker compose -f docker-compose-cpu.yml logs -f asr_worker
docker compose -f docker-compose-cpu.yml logs -f local_llm_combiner
```

## Ports and Services

- Redis: `localhost:6380` (host) → `6379` (container)
- The `asr_worker` does not expose an HTTP port.
- The `local_llm_combiner` service stays internal on `bugsy_net`; it is not published to the host.

## Configuration (.env)

Edit `.env` to adjust behavior:

- ASR_DEVICE: `cpu` or `cuda` (default `cuda` in sample)
- CUDA_VISIBLE_DEVICES: GPU index list when using CUDA (e.g., `0`)
- ASR_MODEL: model name (e.g., `nvidia/parakeet-tdt-0.6b-v2`)
- ASR_MAX_BATCH / ASR_MAX_WAIT_MS / ASR_MAX_AUDIO_SEC: batching controls
- REDIS_HOST / REDIS_PORT: defaults to `redis:6379` (container)
- LOCAL_LLM_HF_MODEL: local combiner Hugging Face model, e.g. `google/gemma-3-1b-it`
- LOCAL_LLM_LOAD_IN_8BIT: use bitsandbytes 8-bit loading on GPU (`true`/`false`)
- LOCAL_LLM_DEVICE_MAP: Transformers device map, usually `auto` on GPU and `cpu` on Mac
- LOCAL_LLM_MAX_CONCURRENCY: maximum non-batched local LLM generations running at once
- LOCAL_LLM_BATCH_ENABLED: batch local LLM requests inside the HTTP service
- LOCAL_LLM_MAX_BATCH: maximum number of compatible requests per generation batch
- LOCAL_LLM_MAX_WAIT_MS: how long to wait for more compatible requests before generating
- LOCAL_LLM_MAX_QUEUE_SIZE: maximum queued local LLM requests before returning `503`
- LOCAL_LLM_GENERATE_MAX_TIME_S: optional Transformers generation time cap; `0` disables it
- LOCAL_LLM_SERVER_TIMEOUT_S: uvicorn keep-alive timeout for the local LLM service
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
