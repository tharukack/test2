import asyncio
import logging
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any

import torch
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from transformers import AutoTokenizer, BitsAndBytesConfig

try:
    from transformers import Gemma3ForCausalLM
except ImportError:  # pragma: no cover - only used with older transformers builds.
    from transformers import AutoModelForCausalLM as Gemma3ForCausalLM


logging.basicConfig(
    level=os.getenv("LOCAL_LLM_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("local_llm_combiner")


MODEL_ID = os.getenv("LOCAL_LLM_HF_MODEL", "google/gemma-3-1b-it")
LOAD_IN_8BIT = os.getenv("LOCAL_LLM_LOAD_IN_8BIT", "true").lower() in {"1", "true", "yes", "on"}
DEVICE_MAP = os.getenv("LOCAL_LLM_DEVICE_MAP", "auto")
MAX_CONCURRENCY = max(1, int(os.getenv("LOCAL_LLM_MAX_CONCURRENCY", "1")))
DEFAULT_MAX_TOKENS = int(os.getenv("LOCAL_LLM_DEFAULT_MAX_TOKENS", "180"))
BATCH_ENABLED = os.getenv("LOCAL_LLM_BATCH_ENABLED", "true").lower() in {"1", "true", "yes", "on"}
MAX_BATCH = max(1, int(os.getenv("LOCAL_LLM_MAX_BATCH", "2")))
MAX_WAIT_MS = max(0.0, float(os.getenv("LOCAL_LLM_MAX_WAIT_MS", "20")))
MAX_QUEUE_SIZE = max(1, int(os.getenv("LOCAL_LLM_MAX_QUEUE_SIZE", "100")))
GENERATE_MAX_TIME_S = max(0.0, float(os.getenv("LOCAL_LLM_GENERATE_MAX_TIME_S", "0")))


class ChatMessage(BaseModel):
    role: str
    content: Any


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[ChatMessage]
    temperature: float = 0.0
    top_p: float = 1.0
    max_tokens: int = Field(DEFAULT_MAX_TOKENS, alias="max_tokens")


app = FastAPI(title="Local LLM Combiner", version="1.0.0")
generation_semaphore = asyncio.Semaphore(MAX_CONCURRENCY)

tokenizer = None
model = None
batch_queue: asyncio.Queue | None = None
batch_worker_task: asyncio.Task | None = None


@dataclass
class QueuedChatRequest:
    request: ChatCompletionRequest
    future: asyncio.Future
    request_id: str
    received_at: float


def _load_model() -> None:
    global tokenizer, model

    logger.info(
        "Loading local LLM model=%s load_in_8bit=%s device_map=%s max_concurrency=%s",
        MODEL_ID,
        LOAD_IN_8BIT,
        DEVICE_MAP,
        MAX_CONCURRENCY,
    )

    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "left"

    model_kwargs: dict[str, Any] = {}
    if DEVICE_MAP:
        model_kwargs["device_map"] = DEVICE_MAP

    if LOAD_IN_8BIT:
        model_kwargs["quantization_config"] = BitsAndBytesConfig(load_in_8bit=True)
    else:
        model_kwargs["torch_dtype"] = torch.float16 if torch.cuda.is_available() else torch.float32

    model = Gemma3ForCausalLM.from_pretrained(MODEL_ID, **model_kwargs).eval()

    if not LOAD_IN_8BIT and not DEVICE_MAP and torch.cuda.is_available():
        model.to("cuda")

    logger.info("Local LLM loaded on device=%s", _model_device())


@app.on_event("startup")
async def startup() -> None:
    global batch_queue, batch_worker_task

    await asyncio.to_thread(_load_model)
    if BATCH_ENABLED:
        batch_queue = asyncio.Queue(maxsize=MAX_QUEUE_SIZE)
        batch_worker_task = asyncio.create_task(_batch_worker())
        logger.info(
            "Local LLM batching enabled max_batch=%s max_wait_ms=%s max_queue_size=%s",
            MAX_BATCH,
            MAX_WAIT_MS,
            MAX_QUEUE_SIZE,
        )


@app.on_event("shutdown")
async def shutdown() -> None:
    if batch_worker_task is not None:
        batch_worker_task.cancel()
        try:
            await batch_worker_task
        except asyncio.CancelledError:
            pass


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok" if model is not None and tokenizer is not None else "loading",
        "model": MODEL_ID,
        "max_concurrency": MAX_CONCURRENCY,
        "load_in_8bit": LOAD_IN_8BIT,
        "batch_enabled": BATCH_ENABLED,
        "max_batch": MAX_BATCH,
        "max_wait_ms": MAX_WAIT_MS,
        "queue_size": batch_queue.qsize() if batch_queue is not None else 0,
        "generate_max_time_s": GENERATE_MAX_TIME_S,
    }


@app.get("/v1/models")
def models() -> dict[str, Any]:
    return {
        "object": "list",
        "data": [
            {
                "id": MODEL_ID,
                "object": "model",
                "created": 0,
                "owned_by": "local",
            }
        ],
    }


@app.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest) -> dict[str, Any]:
    request_id = uuid.uuid4().hex[:12]
    received_at = time.monotonic()
    logger.info(
        "Local LLM request received request_id=%s batch_enabled=%s model=%s messages=%s max_tokens=%s temperature=%s queue_size=%s",
        request_id,
        BATCH_ENABLED,
        request.model or MODEL_ID,
        len(request.messages),
        request.max_tokens,
        request.temperature,
        batch_queue.qsize() if batch_queue is not None else 0,
    )

    if model is None or tokenizer is None:
        logger.warning("Local LLM request rejected request_id=%s reason=model_not_loaded", request_id)
        raise HTTPException(status_code=503, detail="model_not_loaded")

    if BATCH_ENABLED:
        return await _enqueue_batch_request(request, request_id, received_at)

    async with generation_semaphore:
        try:
            result = await asyncio.to_thread(_generate_chat_completion, request)
            logger.info(
                "Local LLM request completed request_id=%s elapsed_ms=%.1f",
                request_id,
                (time.monotonic() - received_at) * 1000,
            )
            return result
        except Exception as exc:
            logger.exception("Local LLM generation failed request_id=%s", request_id)
            raise HTTPException(status_code=500, detail=str(exc)) from exc


def _generate_chat_completion(request: ChatCompletionRequest) -> dict[str, Any]:
    return _generate_chat_completion_batch([request])[0]


async def _enqueue_batch_request(
    request: ChatCompletionRequest,
    request_id: str,
    received_at: float,
) -> dict[str, Any]:
    if batch_queue is None:
        logger.warning("Local LLM request rejected request_id=%s reason=batch_queue_not_ready", request_id)
        raise HTTPException(status_code=503, detail="batch_queue_not_ready")

    loop = asyncio.get_running_loop()
    future = loop.create_future()
    item = QueuedChatRequest(
        request=request,
        future=future,
        request_id=request_id,
        received_at=received_at,
    )

    try:
        batch_queue.put_nowait(item)
    except asyncio.QueueFull as exc:
        logger.warning("Local LLM request rejected request_id=%s reason=queue_full", request_id)
        raise HTTPException(status_code=503, detail="local_llm_queue_full") from exc

    logger.info(
        "Local LLM request queued request_id=%s queue_size=%s",
        request_id,
        batch_queue.qsize(),
    )

    try:
        result = await future
        logger.info(
            "Local LLM request returned request_id=%s elapsed_ms=%.1f",
            request_id,
            (time.monotonic() - received_at) * 1000,
        )
        return result
    except asyncio.CancelledError:
        future.cancel()
        logger.info(
            "Local LLM request cancelled request_id=%s elapsed_ms=%.1f",
            request_id,
            (time.monotonic() - received_at) * 1000,
        )
        raise


async def _batch_worker() -> None:
    pending: list[QueuedChatRequest] = []

    while True:
        if pending:
            first_item = pending.pop(0)
        else:
            first_item = await batch_queue.get()

        batch = [first_item]
        batch_key = _request_batch_key(first_item.request)
        deadline = asyncio.get_running_loop().time() + (MAX_WAIT_MS / 1000.0)

        while len(batch) < MAX_BATCH:
            timeout_s = deadline - asyncio.get_running_loop().time()
            if timeout_s <= 0:
                break

            try:
                next_item = (
                    pending.pop(0)
                    if pending
                    else await asyncio.wait_for(batch_queue.get(), timeout=timeout_s)
                )
            except asyncio.TimeoutError:
                break

            if _request_batch_key(next_item.request) != batch_key:
                pending.append(next_item)
                break

            batch.append(next_item)

        active_items = [item for item in batch if not item.future.cancelled()]
        try:
            if active_items:
                batch_started_at = time.monotonic()
                logger.info(
                    "Local LLM batch started batch_size=%s request_ids=%s queue_wait_ms=%s",
                    len(active_items),
                    [item.request_id for item in active_items],
                    [
                        round((batch_started_at - item.received_at) * 1000, 1)
                        for item in active_items
                    ],
                )
                results = await asyncio.to_thread(
                    _generate_chat_completion_batch,
                    [item.request for item in active_items],
                )
                for item, result in zip(active_items, results):
                    if not item.future.done():
                        item.future.set_result(result)
                logger.info(
                    "Local LLM batch completed batch_size=%s request_ids=%s elapsed_ms=%.1f",
                    len(active_items),
                    [item.request_id for item in active_items],
                    (time.monotonic() - batch_started_at) * 1000,
                )
        except Exception as exc:
            logger.exception(
                "Local LLM batched generation failed request_ids=%s",
                [item.request_id for item in active_items],
            )
            for item in active_items:
                if not item.future.done():
                    item.future.set_exception(HTTPException(status_code=500, detail=str(exc)))
        finally:
            for _item in batch:
                batch_queue.task_done()


def _request_batch_key(request: ChatCompletionRequest) -> tuple[int, float, float]:
    return (
        max(1, int(request.max_tokens)),
        float(request.temperature),
        float(request.top_p),
    )


def _generate_chat_completion_batch(requests: list[ChatCompletionRequest]) -> list[dict[str, Any]]:
    if not requests:
        return []

    trace_id = uuid.uuid4().hex[:12]
    started_at = time.monotonic()

    prompt_texts = []
    for request in requests:
        messages = [_normalize_message(message) for message in request.messages]
        prompt_texts.append(_messages_to_prompt(messages))
    prompts_built_at = time.monotonic()
    logger.info(
        "Local LLM prompts built trace_id=%s batch_size=%s elapsed_ms=%.1f prompt_chars=%s",
        trace_id,
        len(requests),
        (prompts_built_at - started_at) * 1000,
        [len(text) for text in prompt_texts],
    )

    inputs = tokenizer(
        prompt_texts,
        padding=True,
        return_tensors="pt",
    ).to(_model_device())
    input_width = int(inputs["input_ids"].shape[-1])
    input_token_counts = [int(count) for count in inputs["attention_mask"].sum(dim=1).tolist()]
    tokenized_at = time.monotonic()
    logger.info(
        "Local LLM tokenized trace_id=%s batch_size=%s elapsed_ms=%.1f input_width=%s input_tokens=%s device=%s",
        trace_id,
        len(requests),
        (tokenized_at - prompts_built_at) * 1000,
        input_width,
        input_token_counts,
        _model_device(),
    )

    first_request = requests[0]

    generate_kwargs: dict[str, Any] = {
        "max_new_tokens": max(1, int(first_request.max_tokens)),
        "do_sample": first_request.temperature > 0,
        "pad_token_id": tokenizer.pad_token_id,
        "eos_token_id": tokenizer.eos_token_id,
    }

    if first_request.temperature > 0:
        generate_kwargs["temperature"] = first_request.temperature
        generate_kwargs["top_p"] = first_request.top_p

    if GENERATE_MAX_TIME_S > 0:
        generate_kwargs["max_time"] = GENERATE_MAX_TIME_S

    logger.info(
        "Local LLM generate started trace_id=%s batch_size=%s max_new_tokens=%s temperature=%s max_time_s=%s",
        trace_id,
        len(requests),
        generate_kwargs["max_new_tokens"],
        first_request.temperature,
        GENERATE_MAX_TIME_S or None,
    )
    with torch.inference_mode():
        output_ids = model.generate(**inputs, **generate_kwargs)
    generated_at = time.monotonic()
    logger.info(
        "Local LLM generate finished trace_id=%s batch_size=%s elapsed_ms=%.1f",
        trace_id,
        len(requests),
        (generated_at - tokenized_at) * 1000,
    )

    new_tokens = output_ids[:, input_width:]
    decoded_texts = tokenizer.batch_decode(new_tokens, skip_special_tokens=True)
    decoded_at = time.monotonic()
    logger.info(
        "Local LLM decoded trace_id=%s batch_size=%s elapsed_ms=%.1f output_tokens=%s total_elapsed_ms=%.1f",
        trace_id,
        len(requests),
        (decoded_at - generated_at) * 1000,
        [_count_generated_tokens(tokens) for tokens in new_tokens],
        (decoded_at - started_at) * 1000,
    )

    results = []
    for index, request in enumerate(requests):
        text = decoded_texts[index].strip()
        completion_token_count = _count_generated_tokens(new_tokens[index])
        input_token_count = input_token_counts[index]
        results.append(
            {
                "id": f"chatcmpl-{uuid.uuid4().hex}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": request.model or MODEL_ID,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": text},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": input_token_count,
                    "completion_tokens": completion_token_count,
                    "total_tokens": input_token_count + completion_token_count,
                },
            }
        )

    logger.debug("Generated local LLM batch size=%s", len(requests))
    return results


def _messages_to_prompt(messages: list[dict[str, Any]]) -> str:
    try:
        return tokenizer.apply_chat_template(
            messages,
            add_generation_prompt=True,
            tokenize=False,
        )
    except Exception:
        logger.warning("Chat template rejected messages; retrying with system text folded into user prompt")
        return tokenizer.apply_chat_template(
            _fold_system_messages(messages),
            add_generation_prompt=True,
            tokenize=False,
        )


def _normalize_message(message: ChatMessage) -> dict[str, Any]:
    return {
        "role": message.role,
        "content": [{"type": "text", "text": _content_to_text(message.content)}],
    }


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") == "text" and isinstance(item.get("text"), str):
                    parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)

    return str(content)


def _fold_system_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    system_texts = []
    folded = []

    for message in messages:
        if message["role"] == "system":
            system_texts.append(_content_to_text(message["content"]))
        else:
            folded.append(message)

    if system_texts and folded:
        first_user_index = next((i for i, item in enumerate(folded) if item["role"] == "user"), None)
        if first_user_index is not None:
            original_text = _content_to_text(folded[first_user_index]["content"])
            folded[first_user_index] = {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "\n\n".join(system_texts + [original_text]),
                    }
                ],
            }

    return folded


def _model_device() -> torch.device:
    try:
        return next(model.parameters()).device
    except StopIteration:
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")


def _count_generated_tokens(token_ids: torch.Tensor) -> int:
    pad_token_id = tokenizer.pad_token_id
    if pad_token_id is None:
        return int(token_ids.numel())
    return int((token_ids != pad_token_id).sum().item())
