#!/bin/sh
set -eu

/app/llama-server "$@" &
server_pid="$!"

stop_server() {
  if kill -0 "$server_pid" 2>/dev/null; then
    kill -TERM "$server_pid" 2>/dev/null || true
    wait "$server_pid" 2>/dev/null || true
  fi
}

trap stop_server INT TERM

warm_up() {
  if [ "${LOCAL_LLM_WARMUP_ENABLED:-true}" != "true" ]; then
    echo "Local LLM warmup skipped: disabled"
    return 0
  fi

  url="http://127.0.0.1:8000"
  retries="${LOCAL_LLM_WARMUP_RETRIES:-60}"
  interval="${LOCAL_LLM_WARMUP_INTERVAL_S:-2}"
  timeout="${LOCAL_LLM_WARMUP_TIMEOUT_S:-120}"
  tokens="${LOCAL_LLM_WARMUP_MAX_TOKENS:-8}"
  chat_retries="${LOCAL_LLM_WARMUP_CHAT_RETRIES:-3}"

  echo "Local LLM warmup waiting url=${url} retries=${retries} interval_s=${interval}"
  ready=0
  attempt=1
  while [ "$attempt" -le "$retries" ]; do
    if curl -fsS --max-time "$timeout" "${url}/health" >/dev/null 2>&1 ||
       curl -fsS --max-time "$timeout" "${url}/v1/models" >/dev/null 2>&1; then
      ready=1
      break
    fi

    if ! kill -0 "$server_pid" 2>/dev/null; then
      echo "Local LLM warmup failed: llama-server exited before ready"
      return 0
    fi

    echo "Local LLM warmup waiting attempt=${attempt}/${retries}"
    sleep "$interval"
    attempt=$((attempt + 1))
  done

  if [ "$ready" != "1" ]; then
    echo "Local LLM warmup failed: server not ready"
    return 0
  fi

  model="${LOCAL_LLM_WARMUP_MODEL:-${LOCAL_LLM_GGUF_MODEL:-local}}"
  payload=$(printf '{"model":"%s","messages":[{"role":"system","content":"/no_think You are warming up the local HeartBug response combiner."},{"role":"user","content":"/no_think Reply with only: OK"}],"chat_template_kwargs":{"enable_thinking":false},"temperature":0.0,"max_tokens":%s,"stream":false}' "$model" "$tokens")

  chat_attempt=1
  while [ "$chat_attempt" -le "$chat_retries" ]; do
    start=$(date +%s)
    echo "Local LLM warmup started attempt=${chat_attempt}/${chat_retries} model=${model} max_tokens=${tokens} timeout_s=${timeout}"

    if response=$(curl -fsS --max-time "$timeout" -H "Content-Type: application/json" -X POST "${url}/v1/chat/completions" -d "$payload"); then
      end=$(date +%s)
      elapsed=$((end - start))
      bytes=$(printf "%s" "$response" | wc -c | tr -d " ")
      echo "Local LLM warmup done attempt=${chat_attempt}/${chat_retries} elapsed_s=${elapsed} response_bytes=${bytes}"
      return 0
    fi

    code="$?"
    echo "Local LLM warmup chat attempt failed attempt=${chat_attempt}/${chat_retries} exit_code=${code}"
    if [ "$chat_attempt" -lt "$chat_retries" ]; then
      sleep "$interval"
    fi
    chat_attempt=$((chat_attempt + 1))
  done

  echo "Local LLM warmup finished status=failed attempts=${chat_retries}"
}

warm_up &
warmup_pid="$!"

wait "$server_pid"
server_status="$?"

if kill -0 "$warmup_pid" 2>/dev/null; then
  kill -TERM "$warmup_pid" 2>/dev/null || true
  wait "$warmup_pid" 2>/dev/null || true
fi

exit "$server_status"
