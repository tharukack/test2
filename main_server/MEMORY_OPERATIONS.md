# Bugsy persistent memory operations

Bugsy keeps Redis chat history as short-term context and uses Hindsight only for durable,
patient-scoped memory. Hindsight is private on `bugsy_net`; it has no host port or Control
Plane container. The API image and Python client are pinned to 0.9.0, and the API image is
also pinned to the multi-platform digest.

The pinned open-source image only ships a `sensitive_data` Memory Defense detector. Bugsy
mounts a custom Hindsight extension that instead blocks high-confidence prompt-injection
phrases and retain payloads above 12,000 characters. It intentionally does not enable the
sensitive-data detector because user-reported clinical statements are in retention scope.

## First deployment

Set every memory secret in `.env`, using a separate OpenAI project/key with a spend cap.
The HMAC secret and internal bearer key should each be at least 32 random bytes.

For a fresh PostgreSQL volume, `docker/postgres-init/20-hindsight.sh` creates the restricted
`hindsight` database and owner. PostgreSQL only runs init scripts for a new data directory.
For an existing volume, run the same SQL in that script once as the PostgreSQL administrator
before starting Hindsight. Do not point Hindsight at the `heartbug` database.

Run Bugsy's Alembic migration before enabling memory. Start with all three feature switches
off, then start `hindsight` and `memory_dispatcher`. Confirm Hindsight `/health`, a test retain,
recall, bank isolation, and deletion. Then enable:

```env
MEMORY_RETAIN_ENABLED=true
MEMORY_RECALL_ENABLED=true
MEMORY_PROMPT_INJECTION_ENABLED=true
```

No patient is eligible until Bugsy has a valid `enrollmentEndDate`. Retention ends at the end
of the enrollment end date plus 30 days. Missing/invalid dates remain blocked.

## Backfill

The backfill uses the same idempotent outbox as live turns and processes oldest first. It is a
dry run unless `--apply` is supplied:

```bash
python -m app.scripts.backfill_memory
python -m app.scripts.backfill_memory --apply
```

It can be stopped and restarted safely. Backfill submissions are capped at two concurrent
operations, inside the dispatcher's global limit of three.

## Internal deletion and inspection

The internal endpoints require `Authorization: Bearer $MEMORY_INTERNAL_API_KEY` and a source
address in `MEMORY_INTERNAL_ALLOWED_CIDRS`:

- `GET /internal/memory/patients/{patientId}` returns extracted facts and provenance only.
- `DELETE /internal/memory/patients/{patientId}/turns/{turnId}` deletes one source document.
- `DELETE /internal/memory/patients/{patientId}` immediately tombstones the patient and deletes
  the bank. A `202` means logical deletion succeeded and physical deletion will be retried.

Never log returned memory content or raw patient identifiers. Hindsight LLM request tracing is
disabled because it stores prompts; audit logging is enabled with seven-day retention.

## Upgrade gate

Do not use floating image or client versions. Before changing 0.9.0 or its digest, run the
bank-isolation, retain retry, temporal contradiction, raw-document-storage, cancellation,
document deletion, bank deletion, prompt-injection, extraction-fidelity, retrieval-precision,
and latency suites described in the implementation plan.
