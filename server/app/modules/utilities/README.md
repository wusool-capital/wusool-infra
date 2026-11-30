# utilities

Cross-cutting infrastructure shared by every other module: logging,
base exceptions, retry-with-backoff, `Money`, DB engine/session wiring,
idempotency, in-process background-task running. Not a bounded context (no
business rules of its own) — kept in the same domain/application/
persistence/api shape as every other module for consistency, and treated
as a **full-access peer module**: other modules import its `persistence/`/
`api/`/`domain/` submodules directly rather than only its Port surface, the
same documented exception `attio` gets.

## Structure

_New to this codebase's layering? See [the modular monolith guide](../../../../docs/internal/dev/MODULAR_MONOLITH_GUIDE.md)._

```
utilities/
  __init__.py                  # __all__ facade — deliberately excludes register_exception_handlers
                                  # (fastapi-dependent) to avoid pulling fastapi into domain/ consumers
  domain/
    errors.py                    # AppError, NotFoundError, ValidationFailedError
    provider_errors.py             # BedrockInvocationError — raised by every Bedrock client
    bedrock.py                     # TRANSIENT_ERROR_CODES — which AWS errors get another attempt
    money.py                       # Money — plain frozen dataclass, not pydantic (domain-purity)
    retry.py                         # retry_with_backoff
    logging.py                         # configure_logging, log_context
  application/ports/
    idempotency.py                 # IdempotencyStore Protocol
    task_runner.py                   # TaskRunner Protocol
  persistence/
    engine.py                    # get_engine(url) / get_sessionmaker(url) — lru_cached per URL
    health.py                      # check_database_connectivity(engine)
    registry.py                      # import_all_models()
    schema_check.py                    # find_schema_drift()
    idempotency.py                       # InMemoryIdempotencyStore + get_shared_idempotency_store()
    task_runner.py                         # InProcessTaskRunner + get_shared_task_runner()
  providers/bedrock/agent.py    # structured_agent + run_bedrock_agent + bedrock_model — the Pydantic AI
                                   # pieces every Bedrock client uses; reached directly, not via __all__
  tests/bedrock_fakes.py        # ScriptedModel, offline_bedrock, bedrock_error — shared by every
                                   # module's Bedrock client tests
  api/handlers.py               # register_exception_handlers — the one fastapi-dependent piece
  secrets_manager.py            # SecretsManagerSettings: base for every module Settings;
                                   # reads /wusool/<env>/toolkit once per process (root, not domain/)
  db_roles.py                   # wusool_app provisioning + admin URL; run by the deploy step, not imported via __all__
```

## Public contract

`__all__`: `AppError`, `BedrockInvocationError`, `NotFoundError`,
`ValidationFailedError`, `Money`, `parse_usd_amount`, `retry_with_backoff`,
`configure_logging`, `log_context`, `EphemeralStore`, `FixedWindowRateLimiter`,
`InMemoryEphemeralStore`, `get_shared_ephemeral_store`, `IdempotencyStore`,
`InMemoryIdempotencyStore`, `TaskRunner`, `InProcessTaskRunner`,
`get_shared_idempotency_store`, `get_shared_task_runner`,
`check_database_connectivity`, `find_schema_drift`, `get_engine`,
`get_sessionmaker`, `import_all_models`, `SecretsManagerSettings`,
`SecretLoadError`, `fetch_toolkit_secret`.

`get_shared_idempotency_store()`/`get_shared_task_runner()` are `lru_cache`d
factories returning one process-wide instance — every Slack handler module
used to construct its own `InMemoryIdempotencyStore()`/`InProcessTaskRunner()`,
fragmenting the same kind of state across up to six separate instances with
no single place to tune the idempotency TTL or drain in-flight background
tasks on shutdown. Every caller already prefixes its idempotency keys by its
own command/action name, so sharing one store across modules carries no
collision risk. Prefer these over constructing `InMemoryIdempotencyStore()`/
`InProcessTaskRunner()` directly — the raw classes stay exported for tests
that want an isolated instance.

`structured_agent`, `run_bedrock_agent` and `bedrock_model`
(`providers/bedrock/agent.py`) are
deliberately **not** in `__all__` — same reasoning as
`register_exception_handlers`: they need `pydantic_ai` and `botocore`, which
`domain/` consumers must not import, so a module's Bedrock client reaches
them via `app.modules.utilities.providers.bedrock.agent` directly. Every
Bedrock call in the server goes through `run_bedrock_agent`: each client
builds its agents with `structured_agent`, whose only output is the schema
as a tool, so Bedrock is forced to answer through the tool and the agent
validates the result. The runner retries transient AWS errors
(`TRANSIENT_ERROR_CODES`, connection failures, but not read timeouts, which
already waited the client's full timeout) three times with backoff,
logs metadata only, and re-raises Pydantic AI errors as content-free
`BedrockInvocationError`s, since they can embed model output.

`register_exception_handlers` is deliberately **not** in `__all__` — a
`bootstrap.py`-level consumer (which already imports `fastapi` itself)
reaches it via `app.modules.utilities.api.handlers` directly instead of the
root facade, so importing anything else from this module never transitively
pulls in `fastapi`.

Each consuming module's `persistence/database.py` wraps `engine.py`/
`health.py`/`registry.py` with that module's own `get_settings().database_url`
baked in, keeping every existing caller's no-arg
`get_engine()`/`get_sessionmaker()`/`check_database_connectivity()` call
signature unchanged.

## Testing

`tests/test_architecture.py` enforces this module's own `domain/`/
`application/` never import its own `persistence/`/`api/`/`fastapi`/
`pydantic`/`sqlalchemy` directly — unaffected by other modules' full-access
exception to reach into `persistence/`/`api/` themselves.

## Where to go next

New to this module? See [`HOW-TO-READ.md`](HOW-TO-READ.md).
