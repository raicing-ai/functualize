"""Shared input preparation service and private one-use consumption token (Wave 3).

Combines direct signature binding (`ArgumentBinder`), config/group field
resolution (`resolve_job_fields`), C5/C6 finding aggregation, wholly-eligible
opt-in missing-input collection (`PromptIfMissing` + explicit `input_collector`),
single-pass Pydantic model validation/instantiation, and an opaque one-use
`PreparedInputToken` bound to job identity and catalog generation (Q2).
"""

from __future__ import annotations

import json
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Annotated, Any, Literal, cast, get_args, get_origin

from functualize._primitives.argument_binding import ArgumentBinder, BindRefusal
from functualize._primitives.effective_inputs import unused_group_options
from functualize._types.annotations import resolved_hints
from functualize._types.cli_markers import PromptIfMissing
from functualize._types.interactivity import (
    PromptChoice,
    PromptCollector,
    PromptIntent,
    PromptRequest,
)
from functualize._types.parameter_contract import (
    Container,
    ParameterContract,
    Scalar,
    Verdict,
)
from functualize._types.redaction import MASK, is_secret_field

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

    from functualize._types.effective_inputs import EffectiveInputContract

__all__ = [
    "InputPreparationService",
    "InputProvenance",
    "PreparationFinding",
    "PreparationOutcome",
    "PreparedInputToken",
    "PreparedInputValues",
    "PreparedTokenError",
]


class PreparedTokenError(RuntimeError):
    """Raised when a prepared input token is reused, wrong-job, disposed, or stale (Q2)."""


@dataclass(frozen=True)
class PreparationFinding:
    """Redacted caller-visible finding produced during input preparation (C6)."""

    code: str
    owner: str
    scope: str
    field: str | None
    source: str
    severity: str = "error"
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize in the C6 diagnostic envelope shape."""
        return {
            "code": self.code,
            "owner": self.owner,
            "scope": self.scope,
            "field": self.field,
            "source": self.source,
            "severity": self.severity,
            "message": self.message,
        }


@dataclass(frozen=True)
class InputProvenance:
    """Redacted provenance record for one prepared input value."""

    owner: str
    scope: str
    field: str
    source: str
    origin: str
    secret: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "owner": self.owner,
            "scope": self.scope,
            "field": self.field,
            "source": self.source,
            "origin": self.origin,
            "secret": self.secret,
        }


@dataclass(frozen=True, repr=False)
class PreparedInputToken:
    """Opaque one-use handle for prepared values; carries no values or secrets."""

    _token_id: str = field(repr=False)
    job_name: str
    generation: Any = None

    def __repr__(self) -> str:
        return "<PreparedInputToken>"


@dataclass(frozen=True)
class PreparedInputValues:
    """Resolved and validated job inputs consumed once from :class:`PreparedInputToken`."""

    kwargs: Mapping[str, Any]
    config_model: Any | None
    group_models: Mapping[str, Any]
    provenance: tuple[InputProvenance, ...]


@dataclass(frozen=True, repr=False)
class PreparationOutcome:
    """Result of one input preparation attempt."""

    ready: bool
    token: PreparedInputToken | None = None
    findings: tuple[PreparationFinding, ...] = ()
    cancelled: bool = False
    provenance: tuple[InputProvenance, ...] = ()

    def __repr__(self) -> str:
        return (
            f"PreparationOutcome(ready={self.ready!r}, cancelled={self.cancelled!r}, "
            f"findings={self.findings!r}, provenance={self.provenance!r})"
        )


@dataclass(frozen=True)
class _MissingTarget:
    """One missing required input awaiting eligibility check and optional prompt."""

    kind: Literal["param", "config", "group"]
    owner: str
    scope: str
    field_name: str
    prompt_marked: bool
    secret: bool
    description: str = ""
    contract: ParameterContract | None = None
    model_class: type | None = None
    annotation: Any = None
    field_info: Any = None
    group_name: str | None = None


_ABSENT = object()


def _is_invocation_only_container(annotation: Any) -> bool:
    origin = get_origin(annotation)
    if origin is Annotated:
        args = get_args(annotation)
        return _is_invocation_only_container(args[0]) if args else False
    if origin is dict:
        return True
    if origin is tuple:
        args = get_args(annotation)
        return not (len(args) == 2 and args[1] is Ellipsis)
    return False


def _enum_choices(annotation: Any) -> list[PromptChoice] | None:
    origin = get_origin(annotation)
    if origin is Annotated:
        args = get_args(annotation)
        return _enum_choices(args[0]) if args else None
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return [
            PromptChoice(value=str(member.value), label=str(member.value))
            for member in annotation
        ]
    return None


def _prompt_marked_field(field_info: Any, annotation: Any) -> bool:
    metadata = list(getattr(field_info, "metadata", ()) or ())
    if get_origin(annotation) is Annotated:
        metadata.extend(get_args(annotation)[1:])
    return any(isinstance(item, PromptIfMissing) for item in metadata)


def _field_type_annotation(model_class: type, field_name: str, field_info: Any) -> Any:
    hints = resolved_hints(model_class)
    base = hints.get(field_name) or getattr(field_info, "annotation", Any)
    metadata = tuple(getattr(field_info, "metadata", ()) or ())
    if metadata and get_origin(base) is not Annotated:
        return cast("Any", Annotated)[(base, *metadata)]
    return base


class InputPreparationService:
    """Prepare direct, config, and group inputs once and guard them with one-use tokens."""

    def __init__(
        self,
        *,
        binder: ArgumentBinder | None = None,
        field_resolver: Callable[..., Sequence[Any]] | None = None,
    ) -> None:
        self._binder = binder or ArgumentBinder()
        self._field_resolver = field_resolver
        self._store: dict[str, tuple[str, Any, PreparedInputValues]] = {}
        self._field_adapters: dict[tuple[type, str], Any] = {}

    def _adapter_for_field(
        self, model_class: type, field_name: str, field_info: Any
    ) -> Any:
        from pydantic import TypeAdapter

        key = (model_class, field_name)
        adapter = self._field_adapters.get(key)
        if adapter is None:
            tp = _field_type_annotation(model_class, field_name, field_info)
            adapter = self._field_adapters[key] = TypeAdapter(tp)
        return adapter

    def _validate_model_field(
        self,
        model_class: type,
        field_name: str,
        field_info: Any,
        value: Any,
        *,
        secret: bool,
    ) -> tuple[Any, str | None]:
        from pydantic import ValidationError

        adapter = self._adapter_for_field(model_class, field_name, field_info)
        annotation = _field_type_annotation(model_class, field_name, field_info)
        candidate = value
        if _is_invocation_only_container(annotation) and isinstance(value, str):
            try:
                candidate = json.loads(value)
            except json.JSONDecodeError as exc:
                return None, f"Invalid JSON value for {field_name!r}: {exc.msg}"
        try:
            return adapter.validate_python(candidate), None
        except ValidationError as exc:
            detail = exc.errors()[0].get("msg", str(exc)) if exc.errors() else str(exc)
            rendered = MASK if secret else repr(value)
            return None, f"Invalid value for {field_name!r}: {rendered} ({detail})"

    def prepare(
        self,
        *,
        job_name: str,
        function: Callable[..., Any],
        contracts: Sequence[ParameterContract],
        kwargs: Mapping[str, Any],
        group_option_values: Mapping[str, Any] = (),  # type: ignore[assignment]
        surface: str = "app.execute",
        config_class: type | None = None,
        config_section: str | None = None,
        config_scope: Literal["group", "job"] = "job",
        effective_contract: EffectiveInputContract | None = None,
        group_configs: Mapping[str, tuple[type, Mapping[str, Any]]] | None = None,
        input_collector: PromptCollector | None = None,
        step_name: str | None = None,
        generation: Any = None,
        strict_sources: bool = False,
    ) -> PreparationOutcome:
        """Evaluate, validate, optionally collect, and store prepared inputs."""
        raw_kwargs = dict(kwargs)
        raw_group_vals = dict(group_option_values or {})
        findings: list[PreparationFinding] = []
        provenance: list[InputProvenance] = []
        missing_targets: list[_MissingTarget] = []

        # Phase 1: admission & unused group-option findings
        if effective_contract is not None:
            for eff_finding in effective_contract.findings:
                owner = (
                    eff_finding.claims[0].owner.path if eff_finding.claims else job_name
                )
                scope = (
                    eff_finding.claims[0].owner.kind.value
                    if eff_finding.claims
                    else "job"
                )
                findings.append(
                    PreparationFinding(
                        code=eff_finding.code,
                        owner=owner,
                        scope=scope,
                        field=eff_finding.name,
                        source="declaration",
                        message=f"Input admission failed ({eff_finding.code}) for {eff_finding.name!r}",
                    )
                )
            for unused in unused_group_options(effective_contract, raw_group_vals):
                owner = unused.claims[0].owner.path if unused.claims else job_name
                scope = unused.claims[0].owner.kind.value if unused.claims else "group"
                findings.append(
                    PreparationFinding(
                        code=unused.code,
                        owner=owner,
                        scope=scope,
                        field=unused.name,
                        source="request",
                        message=f"Unused or unconsumed group option {unused.name!r}",
                    )
                )

        # Phase 2: direct signature parameter validation & aggregation
        caller_contracts = {
            c.name: c
            for c in contracts
            if c.verdict
            in {
                Verdict.ACCEPTED_FLAG,
                Verdict.ACCEPTED_POSITIONAL,
                Verdict.INVOCATION_ONLY,
            }
        }
        config_names = (
            {c.name for c in contracts if c.verdict is Verdict.CONFIG_FIELD}
            | set(getattr(config_class, "model_fields", None) or ())
            if config_class is not None
            else set()
        )
        direct_raw_kwargs = (
            {k: v for k, v in raw_kwargs.items() if k not in config_names}
            if config_names
            else raw_kwargs
        )
        direct_converted, bind_findings, missing_params = self._binder.bind_all(
            function, contracts, direct_raw_kwargs, surface=surface
        )
        for bf in bind_findings:
            findings.append(
                PreparationFinding(
                    code=bf.code,
                    owner=job_name,
                    scope="job",
                    field=bf.argument,
                    source=bf.source,
                    severity=bf.severity,
                    message=bf.message,
                )
            )
        for name in direct_converted:
            contract = caller_contracts.get(name)
            is_secret = (
                contract is not None
                and contract.shape is not None
                and contract.shape.scalar is Scalar.SECRET_STR
            )
            provenance.append(
                InputProvenance(
                    owner=job_name,
                    scope="job",
                    field=name,
                    source="kwargs",
                    origin=surface,
                    secret=is_secret,
                )
            )
        for contract in missing_params:
            is_secret = (
                contract.shape is not None
                and contract.shape.scalar is Scalar.SECRET_STR
            )
            missing_targets.append(
                _MissingTarget(
                    kind="param",
                    owner=job_name,
                    scope="job",
                    field_name=contract.name,
                    prompt_marked=contract.prompt_if_missing,
                    secret=is_secret,
                    description=contract.description,
                    contract=contract,
                )
            )

        # Phase 3: config model & group model resolution (one source read per field)
        config_values: dict[str, Any] = {}
        config_owner = config_section or job_name
        if config_class is not None and self._field_resolver is not None:
            model_fields = getattr(config_class, "model_fields", {})
            cfg_cli = {k: v for k, v in raw_kwargs.items() if k in model_fields}
            config_values = self._collect_model_section(
                model_class=config_class,
                kind="config",
                owner=config_owner,
                scope=config_scope,
                cli_values=cfg_cli,
                findings=findings,
                provenance=provenance,
                missing_targets=missing_targets,
                group_name=None,
                strict_sources=strict_sources,
            )

        group_values_map: dict[str, dict[str, Any]] = {}
        consumed_group_keys: set[str] = set()
        if group_configs and self._field_resolver is not None:
            for group_name, (group_cls, group_cli) in group_configs.items():
                model_fields = getattr(group_cls, "model_fields", {})
                consumed_group_keys.update(model_fields)
                merged_cli = {
                    k: v for k, v in raw_group_vals.items() if k in model_fields
                }
                merged_cli.update(group_cli)
                group_values_map[group_name] = self._collect_model_section(
                    model_class=group_cls,
                    kind="group",
                    owner=group_name,
                    scope="group",
                    cli_values=merged_cli,
                    findings=findings,
                    provenance=provenance,
                    missing_targets=missing_targets,
                    group_name=group_name,
                    strict_sources=strict_sources,
                )

        if effective_contract is None and raw_group_vals:
            for key in sorted(set(raw_group_vals) - consumed_group_keys):
                findings.append(
                    PreparationFinding(
                        code="unused_group_option",
                        owner=job_name,
                        scope="group",
                        field=key,
                        source="request",
                        message=f"Unused or unconsumed group option {key!r}",
                    )
                )

        # Phase 4: check whole eligibility; only collect if ALL missing are marked and no errors exist
        for target in missing_targets:
            if not target.prompt_marked or findings or input_collector is None:
                findings.append(
                    PreparationFinding(
                        code="input_missing",
                        owner=target.owner,
                        scope=target.scope,
                        field=target.field_name,
                        source="declaration",
                        message=f"Required input {target.field_name!r} is missing",
                    )
                )
        if findings:
            return PreparationOutcome(
                ready=False,
                token=None,
                findings=tuple(findings),
                provenance=tuple(provenance),
            )

        for target in missing_targets:
            assert input_collector is not None
            prompt_req = self._build_prompt_request(
                job_name=job_name, step_name=step_name, target=target
            )
            response = input_collector.collect(prompt_req)
            if response.was_cancelled or response.was_timeout:
                findings.append(
                    PreparationFinding(
                        code="collection_cancelled",
                        owner=target.owner,
                        scope=target.scope,
                        field=target.field_name,
                        source="collector",
                        message=f"Collection cancelled for {target.field_name!r}",
                    )
                )
                return PreparationOutcome(
                    ready=False,
                    token=None,
                    findings=tuple(findings),
                    cancelled=True,
                    provenance=tuple(provenance),
                )
            converted, err = self._validate_collected_value(
                function=function, target=target, raw_value=response.value
            )
            if err is not None:
                findings.append(
                    PreparationFinding(
                        code="input_invalid",
                        owner=target.owner,
                        scope=target.scope,
                        field=target.field_name,
                        source="collector",
                        message=err,
                    )
                )
                return PreparationOutcome(
                    ready=False,
                    token=None,
                    findings=tuple(findings),
                    provenance=tuple(provenance),
                )
            if target.kind == "param":
                direct_converted[target.field_name] = converted
            elif target.kind == "config":
                config_values[target.field_name] = converted
            elif target.kind == "group" and target.group_name is not None:
                group_values_map.setdefault(target.group_name, {})[
                    target.field_name
                ] = converted
            provenance.append(
                InputProvenance(
                    owner=target.owner,
                    scope=target.scope,
                    field=target.field_name,
                    source="collector",
                    origin="interactive prompt",
                    secret=target.secret,
                )
            )

        # Phase 5: defaults + single model instantiation + private one-use token storage
        for contract in contracts:
            if contract.verdict not in {
                Verdict.ACCEPTED_FLAG,
                Verdict.ACCEPTED_POSITIONAL,
                Verdict.INVOCATION_ONLY,
            }:
                continue
            if contract.name not in direct_converted and not contract.required:
                direct_converted[contract.name] = self._binder.default_value(
                    function, contract
                )

        config_model: Any | None = None
        if config_class is not None:
            from pydantic import ValidationError

            try:
                config_model = config_class(**config_values)
            except ValidationError as exc:
                detail = (
                    exc.errors()[0].get("msg", str(exc)) if exc.errors() else str(exc)
                )
                findings.append(
                    PreparationFinding(
                        code="input_invalid",
                        owner=config_owner,
                        scope=config_scope,
                        field=None,
                        source="declaration",
                        message=f"Invalid config model for {job_name!r}: {detail}",
                    )
                )
                return PreparationOutcome(
                    ready=False,
                    token=None,
                    findings=tuple(findings),
                    provenance=tuple(provenance),
                )

        group_models: dict[str, Any] = {}
        if group_configs:
            from pydantic import ValidationError

            for group_name, (group_cls, _group_cli) in group_configs.items():
                try:
                    group_models[group_name] = group_cls(
                        **group_values_map.get(group_name, {})
                    )
                except ValidationError as exc:
                    detail = (
                        exc.errors()[0].get("msg", str(exc))
                        if exc.errors()
                        else str(exc)
                    )
                    findings.append(
                        PreparationFinding(
                            code="input_invalid",
                            owner=group_name,
                            scope="group",
                            field=None,
                            source="declaration",
                            message=f"Invalid group options for {group_name!r}: {detail}",
                        )
                    )
                    return PreparationOutcome(
                        ready=False,
                        token=None,
                        findings=tuple(findings),
                        provenance=tuple(provenance),
                    )

        prepared_values = PreparedInputValues(
            kwargs=direct_converted,
            config_model=config_model,
            group_models=group_models,
            provenance=tuple(provenance),
        )
        token_id = secrets.token_urlsafe(24)
        token = PreparedInputToken(
            _token_id=token_id,
            job_name=job_name,
            generation=generation,
        )
        self._store[token_id] = (job_name, generation, prepared_values)
        return PreparationOutcome(
            ready=True,
            token=token,
            findings=(),
            provenance=tuple(provenance),
        )

    def _collect_model_section(
        self,
        *,
        model_class: type,
        kind: Literal["config", "group"],
        owner: str,
        scope: Literal["group", "job"],
        cli_values: dict[str, Any],
        findings: list[PreparationFinding],
        provenance: list[InputProvenance],
        missing_targets: list[_MissingTarget],
        group_name: str | None,
        strict_sources: bool,
    ) -> dict[str, Any]:
        """Resolve and validate one Pydantic config or group model without firing factories."""
        assert self._field_resolver is not None
        model_fields = getattr(model_class, "model_fields", {})
        resolved_fields = self._field_resolver(
            model_class,
            owner,
            scope=scope,
            cli_values=cli_values,
            evaluate_defaults=False,
            **({"strict_sources": True} if strict_sources else {}),
        )
        values: dict[str, Any] = {}
        for rf in resolved_fields:
            field_info = model_fields.get(rf.name)
            if not rf.is_set:
                if rf.required:
                    ann = (
                        _field_type_annotation(model_class, rf.name, field_info)
                        if field_info is not None
                        else Any
                    )
                    marked = (
                        _prompt_marked_field(field_info, ann)
                        if field_info is not None
                        else False
                    )
                    desc = str(getattr(field_info, "description", "") or "")
                    missing_targets.append(
                        _MissingTarget(
                            kind=kind,
                            owner=owner,
                            scope=scope,
                            field_name=rf.name,
                            prompt_marked=marked,
                            secret=rf.secret,
                            description=desc,
                            model_class=model_class,
                            annotation=ann,
                            field_info=field_info,
                            group_name=group_name,
                        )
                    )
                continue
            if rf.source == "default" and getattr(rf, "has_default_factory", False):
                provenance.append(
                    InputProvenance(
                        owner=owner,
                        scope=scope,
                        field=rf.name,
                        source="default",
                        origin="model default",
                        secret=rf.secret,
                    )
                )
                continue
            uses_static_default = (
                rf.source == "default"
                and not rf.required
                and field_info is not None
                and rf.value == getattr(field_info, "default", _ABSENT)
            )
            if not uses_static_default:
                if field_info is not None:
                    validated, err = self._validate_model_field(
                        model_class,
                        rf.name,
                        field_info,
                        rf.value,
                        secret=rf.secret,
                    )
                    if err is not None:
                        findings.append(
                            PreparationFinding(
                                code="input_invalid",
                                owner=owner,
                                scope=scope,
                                field=rf.name,
                                source=rf.source,
                                message=err,
                            )
                        )
                        continue
                    values[rf.name] = validated
                else:
                    values[rf.name] = rf.value
            provenance.append(
                InputProvenance(
                    owner=owner,
                    scope=scope,
                    field=rf.name,
                    source=rf.source,
                    origin=rf.origin,
                    secret=rf.secret,
                )
            )
        return values

    def _build_prompt_request(
        self,
        *,
        job_name: str,
        step_name: str | None,
        target: _MissingTarget,
    ) -> PromptRequest:
        intent = PromptIntent.SECRET_INPUT if target.secret else PromptIntent.TEXT_INPUT
        choices: list[PromptChoice] | None = None
        if not target.secret:
            contract = target.contract
            if contract is not None and contract.shape is not None:
                if contract.shape.scalar is Scalar.BOOL:
                    intent = PromptIntent.SELECT
                    choices = [
                        PromptChoice(value="true", label="Yes"),
                        PromptChoice(value="false", label="No"),
                    ]
                elif contract.shape.enum_values:
                    intent = PromptIntent.SELECT
                    choices = [
                        PromptChoice(value=str(v), label=str(v))
                        for v in contract.shape.enum_values
                    ]
            elif target.annotation is bool or target.annotation is bool | None:
                intent = PromptIntent.SELECT
                choices = [
                    PromptChoice(value="true", label="Yes"),
                    PromptChoice(value="false", label="No"),
                ]
            elif target.annotation is not None:
                enum_choices = _enum_choices(target.annotation)
                if enum_choices:
                    intent = PromptIntent.SELECT
                    choices = enum_choices
        return PromptRequest(
            question=f"Enter value for {target.field_name}",
            intent=intent,
            choices=choices,
            help_text=target.description or None,
            required=True,
            source_job=job_name,
            source_step=step_name,
            context_data={
                "owner": target.owner,
                "scope": target.scope,
                "field": target.field_name,
            },
        )

    def _validate_collected_value(
        self,
        *,
        function: Callable[..., Any],
        target: _MissingTarget,
        raw_value: Any,
    ) -> tuple[Any, str | None]:
        if target.kind == "param" and target.contract is not None:
            contract = target.contract
            candidate = raw_value
            if (
                contract.shape is not None
                and contract.shape.container in {Container.DICT, Container.FIXED_TUPLE}
                and isinstance(raw_value, str)
            ):
                try:
                    candidate = json.loads(raw_value)
                except json.JSONDecodeError as exc:
                    return None, f"Invalid JSON input for {contract.name!r}: {exc.msg}"
            try:
                return self._binder.convert_value(function, contract, candidate), None
            except BindRefusal as refusal:
                return None, refusal.reason
        if target.model_class is not None and target.field_info is not None:
            secret = target.secret or is_secret_field(target.field_info)
            return self._validate_model_field(
                target.model_class,
                target.field_name,
                target.field_info,
                raw_value,
                secret=secret,
            )
        return raw_value, None

    def consume(
        self,
        token: PreparedInputToken,
        *,
        job_name: str,
        generation: Any = None,
    ) -> PreparedInputValues:
        """Consume ``token`` at most once for matching ``job_name`` and ``generation`` (Q2)."""
        entry = self._store.pop(token._token_id, None)
        if entry is None:
            raise PreparedTokenError(
                "Prepared input token has already been consumed, disposed, or never existed"
            )
        expected_job, expected_gen, values = entry
        if expected_job != job_name or token.job_name != job_name:
            raise PreparedTokenError(
                f"Prepared input token belongs to {expected_job!r}, not {job_name!r}"
            )
        if expected_gen != generation:
            raise PreparedTokenError(
                "Catalog generation changed before consumption; re-submit to prepare again"
            )
        return values

    def dispose(self, token: PreparedInputToken | None) -> None:
        """Dispose an unused or aborted token immediately."""
        if token is not None:
            self._store.pop(token._token_id, None)

    @contextmanager
    def use(
        self,
        token: PreparedInputToken,
        *,
        job_name: str,
        generation: Any = None,
    ) -> Iterator[PreparedInputValues]:
        """Consume ``token`` once and ensure cleanup on every exit."""
        try:
            yield self.consume(token, job_name=job_name, generation=generation)
        finally:
            self.dispose(token)
