"""Shared serialization and composable command transactions; no implicit retries."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any, TypeVar, cast

from sqlalchemy import update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError as DatabaseIntegrityError
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_workspace_capability
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_identity import Workspace

F = TypeVar("F", bound=Callable[..., Any])


def lock_workspace(session: Session, workspace_id: str) -> None:
    """Acquire the existing workspace guard before flushing or loading write state.

    Refresh clean identity-map objects after waiting: expire_on_commit=False must
    not let an old aggregate/version survive the serialization boundary. Preserve
    pending changes owned by enclosing commands; their SQL runs under this lock.
    """
    with session.no_autoflush:
        result = cast(
            CursorResult[Any],
            session.execute(
                update(Workspace)
                .where(Workspace.id == workspace_id)
                .values(status=Workspace.status)
                .execution_options(synchronize_session=False)
            ),
        )
        if result.rowcount != 1:
            raise IntegrityError(
                "forbidden", "Workspace authorization is no longer available.", 403
            )
        dirty = set(session.dirty)
        for row in list(session.identity_map.values()):
            if row not in dirty and row not in session.deleted:
                session.expire(row)


_COMMAND_STATE = "ct_command_transaction"


@dataclass
class _CommandState:
    depth: int = 0
    failed: bool = False


def _require_live_command(state: _CommandState) -> None:
    if state.failed:
        raise IntegrityError(
            "command_aborted",
            "A nested command failed; reload and retry the entire operation.",
            409,
        )


def command_commit(session: Session) -> None:
    """Commit the public command once; children only flush under its retained lock."""
    state = session.info.get(_COMMAND_STATE)
    if isinstance(state, _CommandState):
        _require_live_command(state)
        if state.depth > 1:
            session.flush()
            return
    session.commit()


def rollback_on_error[T: Callable[..., Any]](function: T) -> T:
    @wraps(function)
    def command(session: Session, *args: Any, **kwargs: Any) -> Any:
        state = session.info.setdefault(_COMMAND_STATE, _CommandState())
        state.depth += 1
        try:
            _require_live_command(state)
            result = function(session, *args, **kwargs)
            _require_live_command(state)
            return result
        except (OperationalError, DatabaseIntegrityError) as error:
            state.failed = True
            session.rollback()
            raise IntegrityError(
                "state_conflict", "Concurrent or duplicate state change; reload and retry.", 409
            ) from error
        except BaseException:
            state.failed = True
            session.rollback()
            raise
        finally:
            state.depth -= 1
            if state.depth == 0:
                session.info.pop(_COMMAND_STATE, None)

    return cast(T, command)


def workspace_guarded(capability: str) -> Callable[[F], F]:
    def decorate(function: F) -> F:
        @rollback_on_error
        @wraps(function)
        def command(session: Session, ctx: ActorContext, *args: Any, **kwargs: Any) -> Any:
            require_workspace_capability(session, ctx, capability)
            lock_workspace(session, ctx.workspace_id)
            require_workspace_capability(session, ctx, capability)
            return function(session, ctx, *args, **kwargs)

        return cast(F, command)

    return decorate
