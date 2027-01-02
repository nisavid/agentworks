#!/usr/bin/env python3.14
from __future__ import annotations

import argparse
import contextlib
import copy
import errno
import hashlib
import json
import math
import os
import re
import secrets
import stat
import sys
import tomllib
from json import JSONDecodeError
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, TextIO


JSONValue = dict[str, Any] | list[Any] | str | int | float | bool | None

LAYER_PRECEDENCE = [
    "equipment defaults",
    "harness or adapter defaults",
    "organization or tracker policy",
    "repository policy",
    "project or issue-set policy",
    "user/operator local overrides",
    "checkout-local state",
    "session overrides",
]

SOURCE_CATEGORIES = {
    "committed durable config",
    "local-only operator config",
    "checkout-local state",
    "session override",
    "generated cache or state",
    "secret reference source",
}

SOURCE_CATEGORY_LOAD_CONTRACT = {
    "committed durable config": {
        "core_discovery": "none",
        "caller_responsibility": "discover, select, order, and pass source paths",
        "input_surfaces": ["--layer", "layer_paths"],
        "provenance_requirement": "agent_equipment_config.layer metadata",
        "secret_resolution": "unresolved metadata only when present",
    },
    "local-only operator config": {
        "core_discovery": "none",
        "caller_responsibility": "discover, select, order, and pass source paths",
        "input_surfaces": ["--layer", "layer_paths"],
        "provenance_requirement": "agent_equipment_config.layer metadata",
        "secret_resolution": "unresolved metadata only when present",
    },
    "checkout-local state": {
        "core_discovery": "none",
        "caller_responsibility": "discover, select, order, and pass source paths",
        "input_surfaces": ["--layer", "layer_paths"],
        "provenance_requirement": "agent_equipment_config.layer metadata",
        "secret_resolution": "unresolved metadata only when present",
    },
    "generated cache or state": {
        "core_discovery": "none",
        "caller_responsibility": "discover, select, order, and pass source paths",
        "input_surfaces": ["--layer", "layer_paths"],
        "provenance_requirement": "agent_equipment_config.layer metadata",
        "secret_resolution": "unresolved metadata only when present",
    },
    "secret reference source": {
        "core_discovery": "none",
        "caller_responsibility": "discover, select, order, and pass source paths",
        "input_surfaces": ["--layer", "layer_paths"],
        "provenance_requirement": "agent_equipment_config.layer metadata",
        "secret_resolution": "unresolved metadata only when present",
    },
    "session override": {
        "core_discovery": "none",
        "caller_responsibility": "discover, select, order, and pass source paths",
        "input_surfaces": ["--layer", "--plain-handoff", "layer_paths", "plain_handoff_paths"],
        "provenance_requirement": "agent_equipment_config.layer metadata or plain handoff promotion record",
        "secret_resolution": "unresolved metadata only when present",
    },
}

MIGRATION_APPLY_SOURCE_CATEGORIES = {
    "committed durable config",
    "local-only operator config",
}

SECRET_REFERENCE_KINDS = {"env", "keychain", "vault", "harness-secret", "external"}
SECRET_REFERENCE_METADATA_KEYS = {"kind", "name", "scope", "required_for"}
SECRET_VALUE_KEYS = {"value", "secret_value", "resolved_value", "plain_value"}
SECRET_VALUE_KEY_EXACT = {"secret", "secrets", "token", "credential", "credentials", "password", "api_key", "private_key"}
SECRET_VALUE_KEY_SUFFIXES = ("_secret", "_token", "_credential", "_password", "_api_key", "_private_key")
SECRET_CONTEXT_KEYS = {"auth", "authentication", "secret", "secrets", "credential", "credentials"}
SENSITIVE_KEYWORDS = ("secret", "token", "credential", "password", "api_key", "private_key")
REDACTED = "<redacted>"
REQUIRED_FOR_VALUES = {"advisory", "mutation", "always"}
ONBOARDING_STATES = {"first-run", "interrupted", "resume", "restart"}
BLOCKED_CONFIG_SAFETY_STATUSES = {"conflicted", "untrusted", "stale", "unsafe"}
FIRST_RUN_ONBOARDING_STATUSES = {
    "usable": "complete",
    "incomplete": "missing_config_data",
    "conflicted": "blocked_config",
    "untrusted": "blocked_config",
    "stale": "blocked_config",
    "unsafe": "blocked_config",
}
ABSENT = {"presence": "absent"}
MISSING = object()

EQUIPMENT_ID = "agent-equipment-config"
EQUIPMENT_VERSION = "0.2.0"
CAPABILITIES_SCHEMA_VERSION = "agentworks.equipment-capabilities.v1"
SCHEMA_FRAGMENT_SCHEMA_VERSION = "agentworks.config.schema-fragment.v1"
RESERVED_FRAGMENT_NAMESPACES = frozenset({"agent_equipment_config"})
MAX_SCHEMA_FRAGMENT_BYTES = 262_144
MAX_SCHEMA_FRAGMENT_PARSE_DEPTH = 64
MAX_SCHEMA_FRAGMENT_FIELDS = 256
MAX_SCHEMA_FRAGMENT_ENUM_ITEMS = 128
MAX_SCHEMA_FRAGMENT_MIGRATIONS = 64
MAX_SCHEMA_FRAGMENT_SEMANTIC_RULES = 128
MAX_SCHEMA_FRAGMENT_MUTEX_FIELDS = 16
MAX_SCHEMA_FRAGMENT_COMBINATION_FIELDS = 8
MAX_SCHEMA_FRAGMENT_COMBINATIONS = 128
MAX_SCHEMA_FRAGMENT_VALUE_DEPTH = 16
VALID_FIELD_TYPES = frozenset({"string", "integer", "number", "boolean", "object", "array"})
FRAGMENT_NAMESPACE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
FRAGMENT_FIELD_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$")
FRAGMENT_RULE_ID_RE = re.compile(r"^[a-zA-Z0-9_.-]{1,64}$")
DECLARATIVE_RULE_KINDS = frozenset({"require_when", "allowed_combinations", "mutually_exclusive", "forbid_when"})
DECLARATIVE_PREDICATE_KEYS = frozenset({"equals", "not_equals", "in", "not_in", "present"})
REQUESTED_BEHAVIORS = frozenset({"advisory", "mutation"})
FRAGMENT_TOP_LEVEL_KEYS = frozenset(
    {"schema_version", "namespace", "version", "description", "fields", "migrations", "semantic_rules"}
)
FRAGMENT_FIELD_KEYS = frozenset(
    {"type", "required", "default", "enum", "deprecated", "replacement", "description", "secret_reference"}
)
FRAGMENT_MIGRATION_KEYS = frozenset({"from_version", "field_renames", "note"})
FRAGMENT_RULE_KEYS_BY_KIND = {
    "require_when": frozenset(
        {"id", "kind", "requested_behaviors", "path", "message", "when", "require_fields", "require_values"}
    ),
    "allowed_combinations": frozenset(
        {"id", "kind", "requested_behaviors", "path", "message", "when", "fields", "combinations"}
    ),
    "mutually_exclusive": frozenset(
        {"id", "kind", "requested_behaviors", "path", "message", "when", "fields"}
    ),
    "forbid_when": frozenset(
        {"id", "kind", "requested_behaviors", "path", "message", "when"}
    ),
}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Layer:
    name: str
    category: str
    path: str
    precedence: int
    source_order: int
    data: dict[str, Any]
    metadata: dict[str, Any] = field(default_factory=dict)
    trusted: bool = True


@dataclass(frozen=True)
class FieldSpec:
    type: str
    required: bool = False
    default: JSONValue = None
    enum: list[JSONValue] | None = None
    deprecated: bool = False
    replacement: str | None = None
    description: str | None = None
    secret_reference: bool = False


@dataclass(frozen=True)
class MigrationPreview:
    from_version: int
    field_renames: dict[str, str]
    note: str


@dataclass(frozen=True)
class DeclarativeSemanticRule:
    kind: str
    message: str
    requested_behaviors: tuple[str, ...] = ("advisory", "mutation")
    id: str | None = None
    path: str | None = None
    when: dict[str, dict[str, Any]] = field(default_factory=dict)
    require_fields: tuple[str, ...] = ()
    require_values: dict[str, dict[str, Any]] = field(default_factory=dict)
    fields: tuple[str, ...] = ()
    combinations: tuple[dict[str, JSONValue], ...] = ()


@dataclass(frozen=True)
class SchemaFragment:
    namespace: str
    version: int
    fields: dict[str, FieldSpec]
    semantic_validators: tuple[Callable[[dict[str, Any], str], list["Diagnostic"]], ...] = ()
    migrations: tuple[MigrationPreview, ...] = ()
    semantic_rules: tuple[DeclarativeSemanticRule, ...] = ()
    description: str | None = None


@dataclass(frozen=True)
class Diagnostic:
    kind: str
    path: str
    detail: str
    layer: str | None = None
    source: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PolicyLock:
    namespace: str
    field: str
    layer: Layer
    required_for: str
    non_overridable: bool = False
    authority: str | None = None


TYPE_CHECKS: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "boolean": bool,
    "object": dict,
    "array": list,
}


def diagnostic(kind: str, path: str, detail: str, layer: Layer | None = None, *, evidence: dict[str, Any] | None = None) -> Diagnostic:
    return Diagnostic(
        kind=kind,
        path=path,
        detail=detail,
        layer=layer.name if layer else None,
        source=layer.path if layer else None,
        evidence=evidence or {},
    )


def type_matches(value: JSONValue, field_type: str) -> bool:
    if value is None:
        return True
    if field_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if field_type == "number":
        return (isinstance(value, int) and not isinstance(value, bool)) or (
            isinstance(value, float) and math.isfinite(value)
        )
    if field_type not in TYPE_CHECKS:
        raise ConfigError(f"unsupported field type {field_type!r}")
    return isinstance(value, TYPE_CHECKS[field_type])


def json_value_equals(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return left == right
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(json_value_equals(a, b) for a, b in zip(left, right, strict=True))
    if isinstance(left, dict) and isinstance(right, dict):
        return set(left) == set(right) and all(json_value_equals(left[k], right[k]) for k in left)
    return type(left) is type(right) and left == right


def check_json_integer_bounds(value: int, label: str) -> None:
    try:
        str(value)
    except ValueError as exc:
        raise ConfigError(f"{label}: integer exceeds maximum digit limit") from exc


def check_json_value_bounds(value: Any, label: str, *, depth: int = 0) -> None:
    if depth > MAX_SCHEMA_FRAGMENT_VALUE_DEPTH:
        raise ConfigError(f"{label}: value exceeds maximum nesting depth of {MAX_SCHEMA_FRAGMENT_VALUE_DEPTH}")
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, int):
        check_json_integer_bounds(value, label)
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ConfigError(f"{label}: non-finite number is not allowed")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            check_json_value_bounds(item, f"{label}[{index}]", depth=depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ConfigError(f"{label}: object keys must be strings")
            check_json_value_bounds(item, f"{label}.{key}", depth=depth + 1)
        return
    raise ConfigError(f"{label}: unsupported value type {type(value).__name__}")


def validate_registered_fragments(fragments: Iterable[SchemaFragment]) -> list[SchemaFragment]:
    validated: list[SchemaFragment] = []
    seen_namespaces: set[str] = set()
    for fragment in fragments:
        if not isinstance(fragment, SchemaFragment):
            raise ConfigError("registered schema fragment must be a SchemaFragment")
        if not isinstance(fragment.namespace, str) or not FRAGMENT_NAMESPACE_RE.fullmatch(fragment.namespace):
            raise ConfigError(f"invalid schema fragment namespace {fragment.namespace!r}")
        if fragment.namespace in RESERVED_FRAGMENT_NAMESPACES:
            raise ConfigError(f"schema fragment namespace {fragment.namespace!r} is reserved")
        if not isinstance(fragment.version, int) or isinstance(fragment.version, bool) or fragment.version < 1:
            raise ConfigError(f"schema fragment {fragment.namespace!r} version must be a positive integer")
        if fragment.namespace in seen_namespaces:
            raise ConfigError(f"duplicate schema fragment namespace {fragment.namespace!r}")
        seen_namespaces.add(fragment.namespace)
        validated.append(fragment)
    return validated


def reject_json_constant(token: str) -> Any:
    raise ConfigError(f"non-standard JSON constant {token!r} is not allowed")


def json_object_pairs_no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ConfigError(f"duplicate JSON object key {key!r}")
        result[key] = value
    return result


def read_schema_fragment_file(path: Path) -> tuple[str, str]:
    path_text = str(path)
    if "\x00" in path_text:
        raise ConfigError("schema fragment path must not contain NUL bytes")
    suffix = path.suffix.lower()
    if suffix not in {".json", ".toml"}:
        raise ConfigError(f"{path}: schema fragment descriptor must have .json or .toml extension")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except ValueError as exc:
        raise ConfigError(f"{path}: invalid schema fragment path: {exc}") from exc
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ConfigError(f"{path}: schema fragment path must not be a symlink") from exc
        if exc.errno == errno.EISDIR:
            raise ConfigError(f"{path}: schema fragment path must be a regular file") from exc
        raise ConfigError(f"could not open schema fragment {path}: {exc.strerror or exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ConfigError(f"{path}: schema fragment path must be a regular file")
        if st.st_size > MAX_SCHEMA_FRAGMENT_BYTES:
            raise ConfigError(
                f"{path}: schema fragment exceeds maximum size of {MAX_SCHEMA_FRAGMENT_BYTES} bytes"
            )
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, MAX_SCHEMA_FRAGMENT_BYTES + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > MAX_SCHEMA_FRAGMENT_BYTES:
                raise ConfigError(
                    f"{path}: schema fragment exceeds maximum size of {MAX_SCHEMA_FRAGMENT_BYTES} bytes"
                )
        raw = b"".join(chunks)
    except OSError as exc:
        raise ConfigError(f"could not read schema fragment {path}: {exc.strerror or exc}") from exc
    finally:
        os.close(fd)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{path}: schema fragment must be valid UTF-8") from exc
    return suffix, text


def check_schema_fragment_nesting_depth(text: str, suffix: str, path: Path) -> None:
    depth = 0
    index = 0
    length = len(text)
    if suffix == ".json":
        in_string = False
        escape = False
        while index < length:
            ch = text[index]
            if in_string:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_string = False
            else:
                if ch == '"':
                    in_string = True
                elif ch in "{[":
                    depth += 1
                    if depth > MAX_SCHEMA_FRAGMENT_PARSE_DEPTH:
                        raise ConfigError(f"{path}: schema fragment exceeds maximum nesting depth")
                elif ch in "}]":
                    depth = max(0, depth - 1)
            index += 1
        return

    # TOML scanner: skip #, "...", """...""", '...', and '''...'''
    while index < length:
        ch = text[index]
        if ch == "#":
            newline = text.find("\n", index + 1)
            if newline == -1:
                break
            index = newline + 1
            continue
        if ch == '"':
            if text[index : index + 3] == '"""':
                index += 3
                escape = False
                while index < length:
                    c = text[index]
                    if escape:
                        escape = False
                        index += 1
                    elif c == "\\":
                        escape = True
                        index += 1
                    elif text[index : index + 3] == '"""':
                        index += 3
                        extra = 0
                        while extra < 2 and index < length and text[index] == '"':
                            index += 1
                            extra += 1
                        break
                    else:
                        index += 1
                continue
            index += 1
            escape = False
            while index < length:
                c = text[index]
                if escape:
                    escape = False
                elif c == "\\":
                    escape = True
                elif c == '"':
                    index += 1
                    break
                index += 1
            continue
        if ch == "'":
            if text[index : index + 3] == "'''":
                index += 3
                while index < length:
                    if text[index : index + 3] == "'''":
                        index += 3
                        extra = 0
                        while extra < 2 and index < length and text[index] == "'":
                            index += 1
                            extra += 1
                        break
                    index += 1
                continue
            end_quote = text.find("'", index + 1)
            if end_quote == -1:
                break
            index = end_quote + 1
            continue
        if ch in "{[":
            depth += 1
            if depth > MAX_SCHEMA_FRAGMENT_PARSE_DEPTH:
                raise ConfigError(f"{path}: schema fragment exceeds maximum nesting depth")
        elif ch in "}]":
            depth = max(0, depth - 1)
        index += 1


def parse_schema_fragment_text(path: Path, suffix: str, text: str) -> dict[str, Any]:
    check_schema_fragment_nesting_depth(text, suffix, path)
    if suffix == ".json":
        try:
            parsed = json.loads(
                text,
                object_pairs_hook=json_object_pairs_no_duplicates,
                parse_constant=reject_json_constant,
            )
        except RecursionError as exc:
            raise ConfigError(f"{path}: schema fragment exceeds maximum nesting depth") from exc
        except (JSONDecodeError, ConfigError) as exc:
            raise ConfigError(f"{path}: could not parse JSON schema fragment: {exc}") from exc
        except ValueError as exc:
            raise ConfigError(f"{path}: invalid JSON schema fragment") from exc
    else:
        try:
            parsed = tomllib.loads(text)
        except RecursionError as exc:
            raise ConfigError(f"{path}: schema fragment exceeds maximum nesting depth") from exc
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path}: could not parse TOML schema fragment: {exc}") from exc
        except ValueError as exc:
            raise ConfigError(f"{path}: invalid TOML schema fragment") from exc
    if not isinstance(parsed, dict):
        raise ConfigError(f"{path}: schema fragment descriptor must be an object/table")
    return parsed


def validate_closed_keys(mapping: dict[str, Any], allowed: frozenset[str], label: str) -> None:
    unknown = sorted(set(mapping) - allowed)
    if unknown:
        raise ConfigError(f"{label}: unknown key(s): {', '.join(unknown)}")


def field_is_secret_reference_only(field_name: str, field_type: str, is_secret_ref: bool) -> bool:
    return is_secret_ref or (field_type == "object" and sensitive_key(field_name))


def validate_descriptor_field_value(
    value: Any,
    *,
    field_name: str,
    field_type: str,
    is_secret_ref: bool,
    namespace: str,
    label: str,
) -> None:
    check_json_value_bounds(value, label)
    if not type_matches(value, field_type):
        raise ConfigError(f"{label} must match field type {field_type!r}")
    field_path = f"{namespace}.{field_name}"
    strict_secret_violation = (
        (field_type == "object" or is_secret_ref)
        and authoring_secret_reference_violation(
            field_path,
            value,
            declared_secret_reference=is_secret_ref,
        )
    )
    if strict_secret_violation or direct_sensitive_value(value, field_path):
        raise ConfigError(f"{label} must not embed direct secret values")


def parse_rule_field_list(
    raw_fields: Any,
    fields: dict[str, FieldSpec],
    label: str,
    *,
    min_items: int,
    max_items: int | None = None,
    forbid_secret_reference_only: bool = False,
) -> tuple[str, ...]:
    if not isinstance(raw_fields, list) or len(raw_fields) < min_items:
        if min_items == 0:
            raise ConfigError(f"{label} must be an array")
        raise ConfigError(f"{label} must be an array of at least {min_items} declared fields")
    if max_items is not None and len(raw_fields) > max_items:
        raise ConfigError(f"{label} exceeds maximum of {max_items} fields")
    parsed: list[str] = []
    for index, field_name in enumerate(raw_fields):
        if not isinstance(field_name, str) or field_name not in fields:
            raise ConfigError(f"{label}[{index}] references unknown field {field_name!r}")
        if forbid_secret_reference_only and field_is_secret_reference_only(
            field_name,
            fields[field_name].type,
            fields[field_name].secret_reference,
        ):
            raise ConfigError(f"{label}[{index}] cannot reference secret_reference field {field_name!r}")
        if field_name in parsed:
            raise ConfigError(f"{label} contains duplicate {field_name!r}")
        parsed.append(field_name)
    return tuple(parsed)


def parse_declarative_predicate(
    raw: Any,
    field_name: str,
    field_spec: FieldSpec,
    namespace: str,
    label: str,
) -> dict[str, Any]:
    secret_only = field_is_secret_reference_only(field_name, field_spec.type, field_spec.secret_reference)
    if isinstance(raw, dict):
        if not raw:
            raise ConfigError(f"{label}: predicate must not be empty")
        validate_closed_keys(raw, DECLARATIVE_PREDICATE_KEYS, label)
        predicate: dict[str, Any] = {}
        for op, operand in raw.items():
            if op == "present":
                if not isinstance(operand, bool):
                    raise ConfigError(f"{label}.present must be a boolean")
                predicate["present"] = operand
                continue
            if secret_only:
                raise ConfigError(
                    f"{label}.{op}: secret_reference fields only support 'present' predicates"
                )
            if op in {"equals", "not_equals"}:
                if operand is None:
                    raise ConfigError(f"{label}.{op} must not be null; use {{'present': false}} instead")
                validate_descriptor_field_value(
                    operand,
                    field_name=field_name,
                    field_type=field_spec.type,
                    is_secret_ref=field_spec.secret_reference,
                    namespace=namespace,
                    label=f"{label}.{op}",
                )
                predicate[op] = operand
            elif op in {"in", "not_in"}:
                if not isinstance(operand, list) or not operand:
                    raise ConfigError(f"{label}.{op} must be a non-empty array")
                if len(operand) > MAX_SCHEMA_FRAGMENT_ENUM_ITEMS:
                    raise ConfigError(f"{label}.{op} exceeds maximum of {MAX_SCHEMA_FRAGMENT_ENUM_ITEMS} items")
                for index, item in enumerate(operand):
                    if item is None:
                        raise ConfigError(f"{label}.{op}[{index}] must not be null")
                    validate_descriptor_field_value(
                        item,
                        field_name=field_name,
                        field_type=field_spec.type,
                        is_secret_ref=field_spec.secret_reference,
                        namespace=namespace,
                        label=f"{label}.{op}[{index}]",
                    )
                predicate[op] = operand
        return predicate
    if secret_only:
        raise ConfigError(f"{label}: secret_reference fields only support {{'present': true|false}} predicates")
    if raw is None:
        raise ConfigError(f"{label}: predicate value must not be null; use {{'present': false}} instead")
    validate_descriptor_field_value(
        raw,
        field_name=field_name,
        field_type=field_spec.type,
        is_secret_ref=field_spec.secret_reference,
        namespace=namespace,
        label=f"{label}: predicate value",
    )
    return {"equals": raw}


def parse_declarative_condition_map(
    raw: Any,
    fields: dict[str, FieldSpec],
    namespace: str,
    label: str,
    *,
    allow_empty: bool,
) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{label}: must be an object/table")
    if not raw and not allow_empty:
        raise ConfigError(f"{label}: must not be empty")
    parsed: dict[str, dict[str, Any]] = {}
    for field_name, predicate_raw in raw.items():
        if not isinstance(field_name, str) or field_name not in fields:
            raise ConfigError(f"{label}: references unknown field {field_name!r}")
        parsed[field_name] = parse_declarative_predicate(
            predicate_raw,
            field_name,
            fields[field_name],
            namespace,
            f"{label}.{field_name}",
        )
    return parsed


def parse_declarative_semantic_rule(
    raw: Any,
    fields: dict[str, FieldSpec],
    namespace: str,
    label: str,
    seen_ids: set[str],
) -> DeclarativeSemanticRule:
    if not isinstance(raw, dict):
        raise ConfigError(f"{label}: semantic rule must be an object/table")
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in DECLARATIVE_RULE_KINDS:
        raise ConfigError(f"{label}.kind must be one of {sorted(DECLARATIVE_RULE_KINDS)!r}")
    validate_closed_keys(raw, FRAGMENT_RULE_KEYS_BY_KIND[kind], label)

    rule_id = raw.get("id")
    if rule_id is not None:
        if not isinstance(rule_id, str) or not FRAGMENT_RULE_ID_RE.fullmatch(rule_id):
            raise ConfigError(f"{label}.id must match {FRAGMENT_RULE_ID_RE.pattern!r}")
        if rule_id in seen_ids:
            raise ConfigError(f"{label}.id {rule_id!r} is duplicated")
        seen_ids.add(rule_id)

    message = raw.get("message")
    if not isinstance(message, str) or not message.strip():
        raise ConfigError(f"{label}.message must be a non-empty string")

    raw_behaviors = raw.get("requested_behaviors", ["advisory", "mutation"])
    if not isinstance(raw_behaviors, list) or not raw_behaviors:
        raise ConfigError(f"{label}.requested_behaviors must be a non-empty array")
    behaviors: list[str] = []
    for index, behavior in enumerate(raw_behaviors):
        if not isinstance(behavior, str) or behavior not in REQUESTED_BEHAVIORS:
            raise ConfigError(
                f"{label}.requested_behaviors[{index}] must be one of {sorted(REQUESTED_BEHAVIORS)!r}"
            )
        if behavior in behaviors:
            raise ConfigError(f"{label}.requested_behaviors contains duplicate {behavior!r}")
        behaviors.append(behavior)

    rule_path = raw.get("path")
    if rule_path is not None:
        if not isinstance(rule_path, str) or rule_path not in fields:
            raise ConfigError(f"{label}.path must reference a declared field in {namespace!r}")

    when_map: dict[str, dict[str, Any]] = {}
    if "when" in raw:
        when_map = parse_declarative_condition_map(
            raw["when"],
            fields,
            namespace,
            f"{label}.when",
            allow_empty=(kind != "forbid_when"),
        )

    if kind == "require_when":
        req_fields = parse_rule_field_list(
            raw.get("require_fields", []),
            fields,
            f"{label}.require_fields",
            min_items=0,
        )
        req_values: dict[str, dict[str, Any]] = {}
        if "require_values" in raw:
            req_values = parse_declarative_condition_map(
                raw["require_values"],
                fields,
                namespace,
                f"{label}.require_values",
                allow_empty=False,
            )
        if not req_fields and not req_values:
            raise ConfigError(f"{label}: require_when must declare require_fields and/or require_values")
        return DeclarativeSemanticRule(
            kind=kind,
            message=message,
            requested_behaviors=tuple(behaviors),
            id=rule_id,
            path=rule_path,
            when=when_map,
            require_fields=req_fields,
            require_values=req_values,
        )

    if kind == "forbid_when":
        if "when" not in raw:
            raise ConfigError(f"{label}: forbid_when requires a non-empty 'when' condition")
        return DeclarativeSemanticRule(
            kind=kind,
            message=message,
            requested_behaviors=tuple(behaviors),
            id=rule_id,
            path=rule_path,
            when=when_map,
        )

    if kind == "mutually_exclusive":
        parsed_fields = parse_rule_field_list(
            raw.get("fields"),
            fields,
            f"{label}.fields",
            min_items=2,
            max_items=MAX_SCHEMA_FRAGMENT_MUTEX_FIELDS,
        )
        return DeclarativeSemanticRule(
            kind=kind,
            message=message,
            requested_behaviors=tuple(behaviors),
            id=rule_id,
            path=rule_path,
            when=when_map,
            fields=parsed_fields,
        )

    # kind == "allowed_combinations"
    combo_fields = parse_rule_field_list(
        raw.get("fields"),
        fields,
        f"{label}.fields",
        min_items=2,
        max_items=MAX_SCHEMA_FRAGMENT_COMBINATION_FIELDS,
        forbid_secret_reference_only=True,
    )
    raw_combos = raw.get("combinations")
    if not isinstance(raw_combos, list) or not raw_combos:
        raise ConfigError(f"{label}.combinations must be a non-empty array")
    if len(raw_combos) > MAX_SCHEMA_FRAGMENT_COMBINATIONS:
        raise ConfigError(f"{label}.combinations exceeds maximum of {MAX_SCHEMA_FRAGMENT_COMBINATIONS} items")
    expected_keys = frozenset(combo_fields)
    combinations: list[dict[str, JSONValue]] = []
    for combo_index, combo in enumerate(raw_combos):
        combo_label = f"{label}.combinations[{combo_index}]"
        if not isinstance(combo, dict):
            raise ConfigError(f"{combo_label} must be an object/table")
        validate_closed_keys(combo, expected_keys, combo_label)
        missing = sorted(expected_keys - set(combo))
        if missing:
            raise ConfigError(f"{combo_label}: missing field(s): {', '.join(missing)}")
        parsed_combo: dict[str, JSONValue] = {}
        for field_name in combo_fields:
            val = combo[field_name]
            if val is None:
                raise ConfigError(f"{combo_label}.{field_name} must not be null")
            validate_descriptor_field_value(
                val,
                field_name=field_name,
                field_type=fields[field_name].type,
                is_secret_ref=fields[field_name].secret_reference,
                namespace=namespace,
                label=f"{combo_label}.{field_name}",
            )
            parsed_combo[field_name] = val
        combinations.append(parsed_combo)
    return DeclarativeSemanticRule(
        kind=kind,
        message=message,
        requested_behaviors=tuple(behaviors),
        id=rule_id,
        path=rule_path,
        when=when_map,
        fields=combo_fields,
        combinations=tuple(combinations),
    )


def schema_fragment_from_descriptor(
    document: dict[str, Any],
    source_label: str,
) -> SchemaFragment:
    if not isinstance(document, dict):
        raise ConfigError(f"{source_label}: schema fragment descriptor must be an object/table")
    validate_closed_keys(document, FRAGMENT_TOP_LEVEL_KEYS, source_label)

    schema_version = document.get("schema_version")
    if schema_version != SCHEMA_FRAGMENT_SCHEMA_VERSION:
        raise ConfigError(
            f"{source_label}: schema_version must be {SCHEMA_FRAGMENT_SCHEMA_VERSION!r}"
        )

    namespace = document.get("namespace")
    if not isinstance(namespace, str) or not FRAGMENT_NAMESPACE_RE.fullmatch(namespace):
        raise ConfigError(
            f"{source_label}: namespace must be a lowercase identifier matching {FRAGMENT_NAMESPACE_RE.pattern!r}"
        )
    if namespace in RESERVED_FRAGMENT_NAMESPACES:
        raise ConfigError(f"{source_label}: namespace {namespace!r} is reserved")
    if namespace in MCP_FRAGMENT_BUILDERS:
        raise ConfigError(
            f"{source_label}: external schema fragment cannot redefine built-in namespace {namespace!r}"
        )

    version = document.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ConfigError(f"{source_label}: version must be a positive integer")
    check_json_integer_bounds(version, f"{source_label}: version")

    description = document.get("description")
    if description is not None and not isinstance(description, str):
        raise ConfigError(f"{source_label}: description must be a string")

    raw_fields = document.get("fields")
    if not isinstance(raw_fields, dict):
        raise ConfigError(f"{source_label}: fields must be an object/table")
    if len(raw_fields) > MAX_SCHEMA_FRAGMENT_FIELDS:
        raise ConfigError(f"{source_label}: fields exceeds maximum of {MAX_SCHEMA_FRAGMENT_FIELDS} fields")

    parsed_fields: dict[str, FieldSpec] = {}
    pending_replacements: list[tuple[str, str]] = []
    for field_name, raw_spec in raw_fields.items():
        field_label = f"{source_label}: fields.{field_name}"
        if not isinstance(field_name, str) or not FRAGMENT_FIELD_NAME_RE.fullmatch(field_name):
            raise ConfigError(
                f"{source_label}: invalid field name {field_name!r}; must match {FRAGMENT_FIELD_NAME_RE.pattern!r}"
            )
        if not isinstance(raw_spec, dict):
            raise ConfigError(f"{field_label} must be an object/table")
        validate_closed_keys(raw_spec, FRAGMENT_FIELD_KEYS, field_label)

        field_type = raw_spec.get("type")
        if not isinstance(field_type, str) or field_type not in VALID_FIELD_TYPES:
            raise ConfigError(f"{field_label}.type must be one of {sorted(VALID_FIELD_TYPES)!r}")

        required = raw_spec.get("required", False)
        if not isinstance(required, bool):
            raise ConfigError(f"{field_label}.required must be a boolean")

        deprecated = raw_spec.get("deprecated", False)
        if not isinstance(deprecated, bool):
            raise ConfigError(f"{field_label}.deprecated must be a boolean")

        replacement = raw_spec.get("replacement")
        if replacement is not None:
            if not isinstance(replacement, str) or not FRAGMENT_FIELD_NAME_RE.fullmatch(replacement):
                raise ConfigError(f"{field_label}.replacement must be a valid field name")
            if not deprecated:
                raise ConfigError(f"{field_label}.replacement requires deprecated = true")
            if replacement == field_name:
                raise ConfigError(f"{field_label}.replacement cannot reference itself")
            pending_replacements.append((field_name, replacement))

        field_description = raw_spec.get("description")
        if field_description is not None and not isinstance(field_description, str):
            raise ConfigError(f"{field_label}.description must be a string")

        is_secret_ref = raw_spec.get("secret_reference", False)
        if not isinstance(is_secret_ref, bool):
            raise ConfigError(f"{field_label}.secret_reference must be a boolean")
        if is_secret_ref and field_type != "object":
            raise ConfigError(f"{field_label}.secret_reference requires type = 'object'")

        secret_only = field_is_secret_reference_only(field_name, field_type, is_secret_ref)
        enum_values: list[JSONValue] | None = None
        if "enum" in raw_spec:
            if secret_only:
                raise ConfigError(f"{field_label}.enum is not allowed on secret_reference fields")
            raw_enum = raw_spec["enum"]
            if not isinstance(raw_enum, list) or not raw_enum:
                raise ConfigError(f"{field_label}.enum must be a non-empty array")
            if len(raw_enum) > MAX_SCHEMA_FRAGMENT_ENUM_ITEMS:
                raise ConfigError(f"{field_label}.enum exceeds maximum of {MAX_SCHEMA_FRAGMENT_ENUM_ITEMS} items")
            enum_values = []
            for index, item in enumerate(raw_enum):
                if item is None:
                    raise ConfigError(f"{field_label}.enum[{index}] must not be null")
                validate_descriptor_field_value(
                    item,
                    field_name=field_name,
                    field_type=field_type,
                    is_secret_ref=is_secret_ref,
                    namespace=namespace,
                    label=f"{field_label}.enum[{index}]",
                )
                if any(json_value_equals(item, existing) for existing in enum_values):
                    raise ConfigError(f"{field_label}.enum contains duplicate value")
                enum_values.append(item)

        default_value: JSONValue = raw_spec.get("default", None)
        if default_value is not None:
            validate_descriptor_field_value(
                default_value,
                field_name=field_name,
                field_type=field_type,
                is_secret_ref=is_secret_ref,
                namespace=namespace,
                label=f"{field_label}.default",
            )
            if enum_values is not None and not any(json_value_equals(default_value, item) for item in enum_values):
                raise ConfigError(f"{field_label}.default must be one of the declared enum values")

        parsed_fields[field_name] = FieldSpec(
            type=field_type,
            required=required,
            default=default_value,
            enum=enum_values,
            deprecated=deprecated,
            replacement=replacement,
            description=field_description,
            secret_reference=is_secret_ref,
        )

    for field_name, replacement in pending_replacements:
        if replacement not in parsed_fields:
            raise ConfigError(
                f"{source_label}: fields.{field_name}.replacement references unknown field {replacement!r}"
            )

    parsed_migrations: list[MigrationPreview] = []
    if "migrations" in document:
        raw_migrations = document["migrations"]
        if not isinstance(raw_migrations, list):
            raise ConfigError(f"{source_label}: migrations must be an array")
        if len(raw_migrations) > MAX_SCHEMA_FRAGMENT_MIGRATIONS:
            raise ConfigError(
                f"{source_label}: migrations exceeds maximum of {MAX_SCHEMA_FRAGMENT_MIGRATIONS} entries"
            )
        seen_from_versions: set[int] = set()
        for index, raw_migration in enumerate(raw_migrations):
            mig_label = f"{source_label}: migrations[{index}]"
            if not isinstance(raw_migration, dict):
                raise ConfigError(f"{mig_label} must be an object/table")
            validate_closed_keys(raw_migration, FRAGMENT_MIGRATION_KEYS, mig_label)
            from_version = raw_migration.get("from_version")
            if not isinstance(from_version, int) or isinstance(from_version, bool) or from_version < 1:
                raise ConfigError(f"{mig_label}.from_version must be a positive integer")
            check_json_integer_bounds(from_version, f"{mig_label}.from_version")
            if from_version >= version:
                raise ConfigError(f"{mig_label}.from_version must be less than fragment version {version}")
            if from_version in seen_from_versions:
                raise ConfigError(f"{mig_label}.from_version {from_version} is duplicated")
            seen_from_versions.add(from_version)

            note = raw_migration.get("note")
            if not isinstance(note, str) or not note.strip():
                raise ConfigError(f"{mig_label}.note must be a non-empty string")

            raw_renames = raw_migration.get("field_renames", {})
            if not isinstance(raw_renames, dict):
                raise ConfigError(f"{mig_label}.field_renames must be an object/table")
            field_renames: dict[str, str] = {}
            seen_targets: set[str] = set()
            for old_name, new_name in raw_renames.items():
                if not isinstance(old_name, str) or not FRAGMENT_FIELD_NAME_RE.fullmatch(old_name):
                    raise ConfigError(f"{mig_label}.field_renames has invalid source field {old_name!r}")
                if not isinstance(new_name, str) or not FRAGMENT_FIELD_NAME_RE.fullmatch(new_name):
                    raise ConfigError(f"{mig_label}.field_renames has invalid target field {new_name!r}")
                if old_name == new_name:
                    raise ConfigError(f"{mig_label}.field_renames cannot rename {old_name!r} to itself")
                if new_name not in parsed_fields:
                    raise ConfigError(
                        f"{mig_label}.field_renames target {new_name!r} is not declared in fields"
                    )
                if parsed_fields[new_name].type in {"object", "array"}:
                    raise ConfigError(
                        f"{mig_label}.field_renames target {new_name!r} has type {parsed_fields[new_name].type!r}; "
                        "declarative migrations only support scalar field renames"
                    )
                if new_name in seen_targets:
                    raise ConfigError(f"{mig_label}.field_renames has duplicate target field {new_name!r}")
                seen_targets.add(new_name)
                field_renames[old_name] = new_name
            overlapping_renames = sorted(set(field_renames) & seen_targets)
            if overlapping_renames:
                raise ConfigError(
                    f"{mig_label}.field_renames cannot chain renames across field(s): {', '.join(overlapping_renames)}"
                )
            parsed_migrations.append(
                MigrationPreview(from_version=from_version, field_renames=field_renames, note=note)
            )

    parsed_rules: list[DeclarativeSemanticRule] = []
    if "semantic_rules" in document:
        raw_rules = document["semantic_rules"]
        if not isinstance(raw_rules, list):
            raise ConfigError(f"{source_label}: semantic_rules must be an array")
        if len(raw_rules) > MAX_SCHEMA_FRAGMENT_SEMANTIC_RULES:
            raise ConfigError(
                f"{source_label}: semantic_rules exceeds maximum of {MAX_SCHEMA_FRAGMENT_SEMANTIC_RULES} rules"
            )
        seen_ids: set[str] = set()
        for index, raw_rule in enumerate(raw_rules):
            parsed_rules.append(
                parse_declarative_semantic_rule(
                    raw_rule,
                    parsed_fields,
                    namespace,
                    f"{source_label}: semantic_rules[{index}]",
                    seen_ids,
                )
            )

    return SchemaFragment(
        namespace=namespace,
        version=version,
        fields=parsed_fields,
        migrations=tuple(parsed_migrations),
        semantic_rules=tuple(parsed_rules),
        description=description,
    )


def load_schema_fragment(path: Path) -> SchemaFragment:
    suffix, text = read_schema_fragment_file(path)
    document = parse_schema_fragment_text(path, suffix, text)
    return schema_fragment_from_descriptor(document, path.as_posix())


def load_schema_fragments(paths: Iterable[Path]) -> list[SchemaFragment]:
    fragments = [load_schema_fragment(path) for path in paths]
    return validate_registered_fragments(fragments)


def evaluate_declarative_semantic_rules(
    fragment: SchemaFragment,
    plain_values: dict[str, Any],
    requested_behavior: str,
    *,
    present_secret_refs: set[str] | frozenset[str] = frozenset(),
) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []

    def is_present(field_name: str) -> bool:
        field_spec = fragment.fields[field_name]
        if field_is_secret_reference_only(field_name, field_spec.type, field_spec.secret_reference):
            return field_name in present_secret_refs
        if field_name in present_secret_refs:
            return True
        return plain_values.get(field_name) is not None

    def predicate_matches(field_name: str, predicate: dict[str, Any]) -> bool:
        if "present" in predicate and is_present(field_name) != predicate["present"]:
            return False
        actual = plain_values.get(field_name)
        if "equals" in predicate:
            if actual is None or not json_value_equals(actual, predicate["equals"]):
                return False
        if "not_equals" in predicate:
            if actual is not None and json_value_equals(actual, predicate["not_equals"]):
                return False
        if "in" in predicate:
            if actual is None or not any(json_value_equals(actual, item) for item in predicate["in"]):
                return False
        if "not_in" in predicate:
            if actual is not None and any(json_value_equals(actual, item) for item in predicate["not_in"]):
                return False
        return True

    def when_matches(when_map: dict[str, dict[str, Any]]) -> bool:
        return all(predicate_matches(field_name, pred) for field_name, pred in when_map.items())

    for rule in fragment.semantic_rules:
        if requested_behavior not in rule.requested_behaviors:
            continue
        if not when_matches(rule.when):
            continue
        if rule.kind == "require_when":
            missing_req = any(not is_present(field_name) for field_name in rule.require_fields)
            failed_val = any(
                not predicate_matches(field_name, pred) for field_name, pred in rule.require_values.items()
            )
            if missing_req or failed_val:
                target_field = (
                    rule.path
                    or (rule.require_fields[0] if rule.require_fields else None)
                    or (next(iter(rule.require_values)) if rule.require_values else None)
                )
                diag_path = f"{fragment.namespace}.{target_field}" if target_field else fragment.namespace
                diagnostics.append(Diagnostic("semantic conflict", diag_path, rule.message))
        elif rule.kind == "forbid_when":
            target_field = rule.path or (next(iter(rule.when)) if rule.when else None)
            diag_path = f"{fragment.namespace}.{target_field}" if target_field else fragment.namespace
            diagnostics.append(Diagnostic("semantic conflict", diag_path, rule.message))
        elif rule.kind == "allowed_combinations":
            if all(plain_values.get(field_name) is not None for field_name in rule.fields):
                matched = any(
                    all(json_value_equals(plain_values.get(field_name), combo[field_name]) for field_name in rule.fields)
                    for combo in rule.combinations
                )
                if not matched:
                    target_field = rule.path or rule.fields[0]
                    diagnostics.append(
                        Diagnostic("semantic conflict", f"{fragment.namespace}.{target_field}", rule.message)
                    )
        elif rule.kind == "mutually_exclusive":
            active_fields = [
                field_name
                for field_name in rule.fields
                if (
                    plain_values.get(field_name) is True
                    if fragment.fields[field_name].type == "boolean"
                    else is_present(field_name)
                )
            ]
            if len(active_fields) > 1:
                target_field = rule.path or active_fields[0]
                diagnostics.append(
                    Diagnostic("semantic conflict", f"{fragment.namespace}.{target_field}", rule.message)
                )
    return diagnostics


def validate_field(value: JSONValue, field: FieldSpec, path: str, layer: Layer | None) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    if not type_matches(value, field.type):
        diagnostics.append(diagnostic("schema conflict", path, f"expected {field.type}", layer))
    if field.enum is not None and value is not None and not any(json_value_equals(value, item) for item in field.enum):
        diagnostics.append(diagnostic("schema conflict", path, f"expected one of {field.enum!r}", layer))
    if field.deprecated and layer is not None:
        replacement = f"use {path.rsplit('.', 1)[0]}.{field.replacement} instead" if field.replacement else "field is deprecated"
        diagnostics.append(diagnostic("deprecated field", path, replacement, layer))
    return diagnostics


def policy_locks(layer: Layer) -> dict[tuple[str, str], PolicyLock]:
    policy = layer.metadata.get("policy", {})
    if not isinstance(policy, dict):
        raise ConfigError(f"{layer.path}: agent_equipment_config.policy must be a table")
    locks: dict[tuple[str, str], PolicyLock] = {}
    for namespace, fields in policy.items():
        if not isinstance(fields, dict):
            raise ConfigError(f"{layer.path}: agent_equipment_config.policy.{namespace} must be a table")
        for field_name, rule in fields.items():
            if not isinstance(rule, dict):
                raise ConfigError(f"{layer.path}: agent_equipment_config.policy.{namespace}.{field_name} must be a table")
            non_overridable = rule.get("non_overridable", False)
            if not isinstance(non_overridable, bool):
                raise ConfigError(
                    f"{layer.path}: agent_equipment_config.policy.{namespace}.{field_name}.non_overridable must be a boolean"
                )
            authority = rule.get("authority")
            if authority is not None and not isinstance(authority, str):
                raise ConfigError(f"{layer.path}: agent_equipment_config.policy.{namespace}.{field_name}.authority must be a string")
            required_for = rule.get("required_for", "mutation")
            if not isinstance(required_for, str):
                raise ConfigError(f"{layer.path}: agent_equipment_config.policy.{namespace}.{field_name}.required_for must be a string")
            if required_for not in REQUIRED_FOR_VALUES:
                raise ConfigError(
                    f"{layer.path}: agent_equipment_config.policy.{namespace}.{field_name}.required_for must be one of {sorted(REQUIRED_FOR_VALUES)!r}"
                )
            if non_overridable or isinstance(authority, str):
                locks[(namespace, field_name)] = PolicyLock(
                    namespace=namespace,
                    field=field_name,
                    layer=layer,
                    required_for=required_for,
                    non_overridable=non_overridable,
                    authority=authority,
                )
    return locks


def fragment_versions(layer: Layer) -> dict[str, int]:
    versions = layer.metadata.get("fragment_versions", {})
    if not isinstance(versions, dict):
        raise ConfigError(f"{layer.path}: agent_equipment_config.fragment_versions must be a table")
    parsed: dict[str, int] = {}
    for key, value in versions.items():
        if not isinstance(value, int) or isinstance(value, bool):
            raise ConfigError(f"{layer.path}: agent_equipment_config.fragment_versions.{key} must be an integer")
        parsed[str(key)] = value
    return parsed


def migration_previews_for_layer(layer: Layer, fragment: SchemaFragment) -> list[dict[str, Any]]:
    source_version = fragment_versions(layer).get(fragment.namespace)
    if source_version is None or source_version >= fragment.version:
        return []
    section = namespace_section(layer, fragment.namespace)
    previews: list[dict[str, Any]] = []
    for migration in fragment.migrations:
        if migration.from_version != source_version:
            continue
        changes = [
            {
                "from": f"{fragment.namespace}.{old_name}",
                "to": f"{fragment.namespace}.{new_name}",
                "value": public_authoring_value(
                    f"{fragment.namespace}.{new_name}",
                    section[old_name],
                    fragments=[fragment],
                ),
            }
            for old_name, new_name in migration.field_renames.items()
            if old_name in section
        ]
        changes.append(
            {
                "operation": "update fragment version",
                "path": f"agent_equipment_config.fragment_versions.{fragment.namespace}",
                "from": source_version,
                "to": fragment.version,
            }
        )
        previews.append(
            {
                "namespace": fragment.namespace,
                "source": layer.path,
                "from_version": source_version,
                "to_version": fragment.version,
                "note": migration.note,
                "changes": changes,
                "audit_preview": {
                    "action": "migration apply preview",
                    "source": layer.path,
                    "namespace": fragment.namespace,
                    "from_version": source_version,
                    "to_version": fragment.version,
                    "would_rewrite_source": False,
                },
            }
        )
    if previews:
        return previews
    return [
        {
            "namespace": fragment.namespace,
            "source": layer.path,
            "from_version": source_version,
            "to_version": fragment.version,
            "note": "no registered migration preview",
            "changes": [],
            "audit_preview": {
                "action": "migration apply preview",
                "source": layer.path,
                "namespace": fragment.namespace,
                "from_version": source_version,
                "to_version": fragment.version,
                "would_rewrite_source": False,
            },
        }
    ]


def migration_for_version(fragment: SchemaFragment, source_version: int) -> MigrationPreview | None:
    for migration in fragment.migrations:
        if migration.from_version == source_version:
            return migration
    return None


def migration_source_durability(layer: Layer) -> tuple[str, bool]:
    if layer.category == "committed durable config":
        return ("durable project evidence", True)
    return ("instance-scoped local evidence", False)


def migration_apply_authority(layers: list[Layer], apply_authority: str | None, target_layer: Layer) -> tuple[bool, str]:
    if apply_authority == "operator":
        return True, "operator"
    for layer in layers:
        if not layer.trusted:
            continue
        if layer.precedence > target_layer.precedence:
            continue
        if layer.precedence == target_layer.precedence and layer.source_order > target_layer.source_order:
            continue
        authority_table = layer.metadata.get("authority", {})
        if isinstance(authority_table, dict) and authority_table.get("config_migration_apply") == "usable":
            return True, f"configured:{layer.name}:{layer.path}"
    return False, "not supplied"


def migration_apply_audit_record(
    layer: Layer,
    fragment: SchemaFragment,
    *,
    from_version: int,
    decision: str,
    authority: str | None,
    action: str = "migration apply decision",
    reason: str | None = None,
    result: str | None = None,
) -> dict[str, Any]:
    durability, project_truth = migration_source_durability(layer)
    record: dict[str, Any] = {
        "action": action,
        "decision": decision,
        "source": layer.path,
        "source_layer": layer.name,
        "source_category": layer.category,
        "namespace": fragment.namespace,
        "from_version": from_version,
        "to_version": fragment.version,
        "write_target": layer.path if layer.category in MIGRATION_APPLY_SOURCE_CATEGORIES else None,
        "authority": authority or "not supplied",
        "artifact_durability": durability,
        "project_truth": project_truth,
        "rollback": "restore the source file from version control or the recorded diff",
    }
    if reason is not None:
        record["reason"] = reason
    if result is not None:
        record["result"] = result
    return record


def migration_change_set(layer: Layer, fragment: SchemaFragment, migration: MigrationPreview, source_version: int) -> tuple[list[dict[str, Any]], str | None]:
    section = namespace_section(layer, fragment.namespace)
    changes: list[dict[str, Any]] = []
    for old_name, new_name in migration.field_renames.items():
        if old_name not in section:
            continue
        if new_name in section:
            return ([], f"migration target field already exists: {fragment.namespace}.{new_name}")
        changes.append(
            {
                "operation": "rename field",
                "from": f"{fragment.namespace}.{old_name}",
                "to": f"{fragment.namespace}.{new_name}",
                "value": public_authoring_value(
                    f"{fragment.namespace}.{new_name}",
                    section[old_name],
                    fragments=[fragment],
                ),
            }
        )
    changes.append(
        {
            "operation": "update fragment version",
            "path": f"agent_equipment_config.fragment_versions.{fragment.namespace}",
            "from": source_version,
            "to": fragment.version,
        }
    )
    return (changes, None)


def projected_migrated_layer(layer: Layer, fragment: SchemaFragment, migration: MigrationPreview) -> Layer:
    data = dict(layer.data)
    section = dict(namespace_section(layer, fragment.namespace))
    for old_name, new_name in migration.field_renames.items():
        if old_name in section and new_name not in section:
            section[new_name] = section.pop(old_name)
    data[fragment.namespace] = section
    metadata = dict(layer.metadata)
    versions = dict(fragment_versions(layer))
    versions[fragment.namespace] = fragment.version
    metadata["fragment_versions"] = versions
    return Layer(
        name=layer.name,
        category=layer.category,
        path=layer.path,
        precedence=layer.precedence,
        source_order=layer.source_order,
        data=data,
        metadata=metadata,
        trusted=layer.trusted,
    )


def migration_apply_candidate_keys(
    layers: list[Layer],
    fragments: list[SchemaFragment],
    *,
    apply: bool,
    apply_authority: str | None,
    target_errors_by_order: dict[int, str | None] | None = None,
) -> set[tuple[int, str]]:
    candidates: set[tuple[int, str]] = set()
    for layer_index, layer in enumerate(layers):
        authorized, _authority = migration_apply_authority(layers, apply_authority, layer)
        target_invalid = apply and bool(
            target_errors_by_order is not None and target_errors_by_order.get(layer.source_order) is not None
        )
        versions = fragment_versions(layer)
        for fragment in fragments:
            source_version = versions.get(fragment.namespace)
            if source_version is None or source_version >= fragment.version:
                continue
            migration = migration_for_version(fragment, source_version)
            if (
                not layer.trusted
                or layer.category not in MIGRATION_APPLY_SOURCE_CATEGORIES
                or target_invalid
                or migration is None
                or (apply and not authorized)
            ):
                continue
            _changes, reason = migration_change_set(layer, fragment, migration, source_version)
            if reason is None:
                candidates.add((layer_index, fragment.namespace))
    return candidates


def projected_migration_layers(
    layers: list[Layer],
    fragments: list[SchemaFragment],
    *,
    accepted_migrations: set[tuple[int, str]] | None = None,
) -> list[Layer]:
    projected: list[Layer] = []
    for layer_index, layer in enumerate(layers):
        next_layer = layer
        for fragment in fragments:
            if accepted_migrations is not None and (layer_index, fragment.namespace) not in accepted_migrations:
                continue
            versions = fragment_versions(next_layer)
            source_version = versions.get(fragment.namespace)
            if source_version is None or source_version >= fragment.version:
                continue
            migration = migration_for_version(fragment, source_version)
            if migration is None:
                continue
            next_layer = projected_migrated_layer(next_layer, fragment, migration)
        projected.append(next_layer)
    return projected


def toml_header_text(line: str) -> str:
    return line.split("#", 1)[0].strip()


def toml_table_bounds(lines: list[str], table_name: str) -> tuple[int, int]:
    header = f"[{table_name}]"
    start = None
    for index, line in enumerate(lines):
        if toml_header_text(line) == header:
            start = index
            break
    if start is None:
        raise ConfigError(f"could not find TOML table {header}")
    end = len(lines)
    for index in range(start + 1, len(lines)):
        stripped = toml_header_text(lines[index])
        if stripped.startswith("[") and stripped.endswith("]"):
            end = index
            break
    return start, end


def toml_key_line_index(lines: list[str], start: int, end: int, key: str) -> int:
    for index in range(start + 1, end):
        stripped = lines[index].lstrip()
        if not stripped.startswith(key):
            continue
        remainder = stripped[len(key):]
        if remainder and (remainder[0].isspace() or remainder.lstrip().startswith("=")):
            return index
    raise ConfigError(f"could not find TOML key {key!r}")


def rename_toml_key(lines: list[str], table_name: str, old_name: str, new_name: str) -> None:
    start, end = toml_table_bounds(lines, table_name)
    index = toml_key_line_index(lines, start, end, old_name)
    line = lines[index]
    stripped = line.lstrip()
    indent = line[: len(line) - len(stripped)]
    lines[index] = f"{indent}{new_name}{stripped[len(old_name):]}"


def update_toml_integer_key(lines: list[str], table_name: str, key: str, value: int) -> None:
    start, end = toml_table_bounds(lines, table_name)
    index = toml_key_line_index(lines, start, end, key)
    line = lines[index]
    stripped = line.lstrip()
    indent = line[: len(line) - len(stripped)]
    newline = "\n" if line.endswith("\n") else ""
    body = line[:-1] if newline else line
    comment_index = body.find("#")
    comment = f"  {body[comment_index:].strip()}" if comment_index >= 0 else ""
    lines[index] = f"{indent}{key} = {value}{comment}{newline}"


def render_migration_source_from_text(text: str, layer: Layer, fragment: SchemaFragment, migration: MigrationPreview) -> str:
    lines = text.splitlines(keepends=True)
    for old_name, new_name in migration.field_renames.items():
        if old_name in namespace_section(layer, fragment.namespace):
            rename_toml_key(lines, fragment.namespace, old_name, new_name)
    update_toml_integer_key(lines, "agent_equipment_config.fragment_versions", fragment.namespace, fragment.version)
    return "".join(lines)


def raw_path_has_trailing_dir_syntax(raw_text: str) -> bool:
    return raw_text.endswith(("/", "\\", "/.", "\\.")) or raw_text in {".", ".."}


def resolve_allowed_write_root(allowed_root: Path | None = None) -> tuple[Path, Path]:
    try:
        raw_root = Path.cwd() if allowed_root is None else allowed_root
    except OSError as exc:
        raise ConfigError(f"allowed write root is not accessible: {exc.strerror or exc}") from exc
    if "\x00" in str(raw_root):
        raise ConfigError("allowed write root must not contain NUL bytes")
    try:
        resolved_root = raw_root.resolve(strict=True)
    except OSError as exc:
        raise ConfigError(f"allowed write root {raw_root} is not accessible: {exc.strerror or exc}") from exc
    if not resolved_root.is_dir():
        raise ConfigError(f"allowed write root {raw_root} must be a directory")
    return Path(os.path.abspath(raw_root)), resolved_root


def open_root_dir_fd_no_follow(
    resolved_root: Path,
    *,
    expected_root_identity: tuple[int, int] | None = None,
) -> int:
    if not resolved_root.is_absolute():
        raise ConfigError(f"allowed write root {resolved_root} must be an absolute path")
    parts = resolved_root.parts
    if not parts:
        raise ConfigError(f"allowed write root {resolved_root} is invalid")
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        dir_fd = os.open(parts[0], dir_flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ConfigError("allowed write root must not traverse or target a symlink") from exc
        raise ConfigError(f"allowed write root {resolved_root} is not accessible: {exc.strerror or exc}") from exc
    try:
        for part in parts[1:]:
            if part in {"", "."}:
                continue
            if part == "..":
                raise ConfigError("allowed write root must not contain '..' segments")
            try:
                next_fd = os.open(part, dir_flags, dir_fd=dir_fd)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ConfigError("allowed write root must not traverse or target a symlink") from exc
                if exc.errno == errno.ENOTDIR:
                    try:
                        if stat.S_ISLNK(os.lstat(part, dir_fd=dir_fd).st_mode):
                            raise ConfigError("allowed write root must not traverse or target a symlink") from exc
                    except OSError:
                        pass
                    raise ConfigError(f"allowed write root {resolved_root} must be a directory") from exc
                raise ConfigError(f"allowed write root {resolved_root} is not accessible: {exc.strerror or exc}") from exc
            os.close(dir_fd)
            dir_fd = next_fd
        st = os.fstat(dir_fd)
        if not stat.S_ISDIR(st.st_mode):
            raise ConfigError(f"allowed write root {resolved_root} must be a directory")
        if expected_root_identity is not None and (st.st_dev, st.st_ino) != expected_root_identity:
            raise ConfigError(
                f"allowed write root {resolved_root} changed device or inode since server startup"
            )
    except BaseException:
        os.close(dir_fd)
        raise
    return dir_fd


@contextlib.contextmanager
def open_pinned_write_root(
    resolved_root: Path,
    *,
    expected_root_identity: tuple[int, int] | None = None,
) -> Iterator[int]:
    root_fd = open_root_dir_fd_no_follow(resolved_root, expected_root_identity=expected_root_identity)
    try:
        yield root_fd
    finally:
        os.close(root_fd)


def capture_allowed_write_root_identity(allowed_root: Path | None = None) -> tuple[int, int]:
    _raw_root_abs, canonical_root = resolve_allowed_write_root(allowed_root)
    with open_pinned_write_root(canonical_root) as root_fd:
        st = os.fstat(root_fd)
        return (st.st_dev, st.st_ino)


def lstat_target_under_root_fd(
    validated_target: Path,
    resolved_root: Path,
    root_fd: int,
) -> os.stat_result | None:
    rel = validated_target.relative_to(resolved_root)
    parts = [part for part in rel.parts if part not in {"", "."}]
    if not parts or any(part == ".." for part in parts):
        raise ConfigError("write target path is invalid")
    nofollow_dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    current_fd = root_fd
    owns_fd = False
    try:
        for part in parts[:-1]:
            try:
                next_fd = os.open(part, nofollow_dir_flags, dir_fd=current_fd)
            except FileNotFoundError:
                return None
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ConfigError("write target path must not traverse or target a symlink") from exc
                if exc.errno == errno.ENOTDIR:
                    try:
                        if stat.S_ISLNK(os.lstat(part, dir_fd=current_fd).st_mode):
                            raise ConfigError("write target path must not traverse or target a symlink") from exc
                    except OSError:
                        pass
                    raise ConfigError("write target parent must be a directory") from exc
                raise
            if owns_fd:
                os.close(current_fd)
            current_fd = next_fd
            owns_fd = True
        try:
            st = os.lstat(parts[-1], dir_fd=current_fd)
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(st.st_mode):
            raise ConfigError("write target path must not traverse or target a symlink")
        return st
    finally:
        if owns_fd:
            os.close(current_fd)


def validate_write_target_under_root_fd(
    target: Path | str,
    *,
    raw_root_abs: Path,
    resolved_root: Path,
    root_fd: int,
    forbidden_write_roots: Iterable[Path] = (),
) -> tuple[Path | None, Path | None, str | None]:
    raw_text = os.fspath(target)
    if not raw_text or "\x00" in raw_text:
        return None, None, "write target path is invalid"
    if raw_path_has_trailing_dir_syntax(raw_text):
        return None, None, "write target path must be a .toml file, not a directory"
    target_path = Path(raw_text)
    if ".." in target_path.parts:
        return None, None, "write target path must not contain '..' segments"
    try:
        root_stat = os.fstat(root_fd)
    except OSError as exc:
        return None, None, f"allowed write root {resolved_root} is not accessible: {exc.strerror or exc}"
    if not stat.S_ISDIR(root_stat.st_mode):
        return None, None, f"allowed write root {resolved_root} must be a directory"
    root_identity = (root_stat.st_dev, root_stat.st_ino)

    abs_target = target_path if target_path.is_absolute() else (Path.cwd() / target_path)
    tail: tuple[str, ...] | None = None
    for prefix in (resolved_root, raw_root_abs):
        try:
            rel = abs_target.relative_to(prefix)
        except ValueError:
            continue
        tail = rel.parts
        break
    if tail is None and not target_path.is_absolute():
        try:
            cwd_stat = os.stat(Path.cwd())
        except OSError:
            cwd_stat = None
        if cwd_stat is not None and (cwd_stat.st_dev, cwd_stat.st_ino) == root_identity:
            tail = target_path.parts
    if tail is None and target_path.is_absolute():
        is_filesystem_root = resolved_root == Path(resolved_root.anchor)
        for ancestor in reversed(abs_target.parents):
            if not is_filesystem_root and ancestor == Path(ancestor.anchor):
                continue
            try:
                anc_stat = os.stat(ancestor)
            except OSError:
                continue
            if not stat.S_ISDIR(anc_stat.st_mode):
                continue
            if (anc_stat.st_dev, anc_stat.st_ino) != root_identity:
                try:
                    anc_resolved = ancestor.resolve(strict=True)
                except OSError:
                    continue
                if anc_resolved.is_relative_to(resolved_root):
                    break
                continue
            try:
                if ancestor.resolve(strict=True) != resolved_root:
                    continue
            except OSError:
                continue
            try:
                tail = abs_target.relative_to(ancestor).parts
            except ValueError:
                continue
            break
    if tail is None:
        return None, None, f"write target must sit under allowed root {resolved_root.as_posix()}"

    clean_parts: list[str] = []
    for part in tail:
        if part in {"", "."}:
            continue
        if part == "..":
            return None, None, "write target path must not contain '..' segments"
        clean_parts.append(part)
    if not clean_parts:
        return None, None, "write target must be a .toml file inside the allowed root"

    nofollow_dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    current_fd = root_fd
    owns_fd = False
    try:
        for index, part in enumerate(clean_parts):
            try:
                st = os.lstat(part, dir_fd=current_fd)
            except FileNotFoundError:
                break
            except OSError as exc:
                return None, None, f"write target path cannot be inspected: {exc.strerror or exc}"
            if stat.S_ISLNK(st.st_mode):
                return None, None, "write target path must not traverse or target a symlink"
            is_last = index == len(clean_parts) - 1
            if is_last:
                if not stat.S_ISREG(st.st_mode):
                    return None, None, "write target must be a regular .toml file"
            else:
                if not stat.S_ISDIR(st.st_mode):
                    return None, None, "write target parent must be a directory"
                try:
                    next_fd = os.open(part, nofollow_dir_flags, dir_fd=current_fd)
                except FileNotFoundError:
                    break
                except OSError as exc:
                    if exc.errno == errno.ELOOP:
                        return None, None, "write target path must not traverse or target a symlink"
                    if exc.errno == errno.ENOTDIR:
                        try:
                            if stat.S_ISLNK(os.lstat(part, dir_fd=current_fd).st_mode):
                                return None, None, "write target path must not traverse or target a symlink"
                        except OSError:
                            pass
                        return None, None, "write target parent must be a directory"
                    return None, None, f"write target path cannot be inspected: {exc.strerror or exc}"
                if owns_fd:
                    os.close(current_fd)
                current_fd = next_fd
                owns_fd = True
    finally:
        if owns_fd:
            os.close(current_fd)

    current = resolved_root.joinpath(*clean_parts)
    try:
        current.relative_to(resolved_root)
    except ValueError:
        return None, None, f"write target must sit under allowed root {resolved_root.as_posix()}"
    if current.suffix != ".toml" or target_path.suffix != ".toml":
        return None, None, "write target must end in .toml"
    for forbidden_root in forbidden_write_roots:
        forbidden_text = os.fspath(forbidden_root)
        if "\x00" in forbidden_text:
            return None, None, "forbidden write root must not contain NUL bytes"
        try:
            resolved_forbidden = Path(forbidden_text).resolve(strict=False)
        except OSError as exc:
            return None, None, f"forbidden write root is not accessible: {exc.strerror or exc}"
        if current == resolved_forbidden or current.is_relative_to(resolved_forbidden):
            return None, None, f"write target must not sit under forbidden root {resolved_forbidden.as_posix()}"
    return current, resolved_root, None


def validate_write_target(
    target: Path | str,
    *,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    root_fd: int | None = None,
    resolved_root: Path | None = None,
    expected_root_identity: tuple[int, int] | None = None,
) -> tuple[Path | None, Path | None, str | None]:
    if (root_fd is None) != (resolved_root is None):
        raise ValueError("root_fd and resolved_root must either both be provided or both be None")
    raw_text = os.fspath(target)
    if not raw_text or "\x00" in raw_text:
        return None, None, "write target path is invalid"
    if raw_path_has_trailing_dir_syntax(raw_text):
        return None, None, "write target path must be a .toml file, not a directory"
    if ".." in Path(raw_text).parts:
        return None, None, "write target path must not contain '..' segments"
    try:
        if resolved_root is not None and root_fd is not None:
            raw_root_abs = Path(os.path.abspath(Path.cwd() if allowed_root is None else allowed_root))
            canonical_root = resolved_root
            if expected_root_identity is not None:
                st = os.fstat(root_fd)
                if (st.st_dev, st.st_ino) != expected_root_identity:
                    return (
                        None,
                        None,
                        f"allowed write root {canonical_root} changed device or inode since server startup",
                    )
        else:
            raw_root_abs, canonical_root = resolve_allowed_write_root(allowed_root)
    except (ConfigError, OSError) as exc:
        return None, None, str(exc)

    if root_fd is not None:
        return validate_write_target_under_root_fd(
            target,
            raw_root_abs=raw_root_abs,
            resolved_root=canonical_root,
            root_fd=root_fd,
            forbidden_write_roots=forbidden_write_roots,
        )
    try:
        with open_pinned_write_root(
            canonical_root,
            expected_root_identity=expected_root_identity,
        ) as pinned_fd:
            return validate_write_target_under_root_fd(
                target,
                raw_root_abs=raw_root_abs,
                resolved_root=canonical_root,
                root_fd=pinned_fd,
                forbidden_write_roots=forbidden_write_roots,
            )
    except ConfigError as exc:
        return None, None, str(exc)


def open_parent_dir_fd_no_follow(
    validated_target: Path,
    resolved_root: Path,
    *,
    root_fd: int | None = None,
) -> tuple[int, str]:
    rel = validated_target.relative_to(resolved_root)
    if not rel.parts:
        raise ConfigError("write target must be a .toml file inside the allowed root")
    nofollow_dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    dir_fd = os.dup(root_fd) if root_fd is not None else open_root_dir_fd_no_follow(resolved_root)
    try:
        for part in rel.parts[:-1]:
            try:
                next_fd = os.open(part, nofollow_dir_flags, dir_fd=dir_fd)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ConfigError("write target path must not traverse or target a symlink") from exc
                if exc.errno == errno.ENOTDIR:
                    try:
                        if stat.S_ISLNK(os.lstat(part, dir_fd=dir_fd).st_mode):
                            raise ConfigError("write target path must not traverse or target a symlink") from exc
                    except OSError:
                        pass
                raise
            os.close(dir_fd)
            dir_fd = next_fd
    except BaseException:
        os.close(dir_fd)
        raise
    return dir_fd, rel.parts[-1]


@contextlib.contextmanager
def resolve_pinned_write_target(
    path: Path | str,
    *,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    validated_root: Path | None = None,
    root_fd: int | None = None,
) -> Iterator[tuple[Path, Path, int]]:
    if validated_root is not None and isinstance(path, Path):
        if root_fd is not None:
            yield path, validated_root, root_fd
        else:
            with open_pinned_write_root(validated_root) as pinned_fd:
                yield path, validated_root, pinned_fd
        return
    _raw_root_abs, resolved_root = resolve_allowed_write_root(allowed_root)
    cm: contextlib.AbstractContextManager[int] = (
        contextlib.nullcontext(root_fd) if root_fd is not None else open_pinned_write_root(resolved_root)
    )
    with cm as pinned_fd:
        validated_path, resolved_root_out, target_error = validate_write_target(
            path,
            allowed_root=allowed_root,
            forbidden_write_roots=forbidden_write_roots,
            root_fd=pinned_fd,
            resolved_root=resolved_root,
        )
        if target_error is not None or validated_path is None or resolved_root_out is None:
            raise ConfigError(target_error or "write target is invalid")
        yield validated_path, resolved_root_out, pinned_fd


def read_regular_text_no_follow(
    path: Path | str,
    *,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    validated_root: Path | None = None,
    root_fd: int | None = None,
) -> str:
    with resolve_pinned_write_target(
        path,
        allowed_root=allowed_root,
        forbidden_write_roots=forbidden_write_roots,
        validated_root=validated_root,
        root_fd=root_fd,
    ) as (validated_path, resolved_root, active_root_fd):
        dir_fd, filename = open_parent_dir_fd_no_follow(validated_path, resolved_root, root_fd=active_root_fd)
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            try:
                fd = os.open(filename, flags, dir_fd=dir_fd)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ConfigError("write target path must not traverse or target a symlink") from exc
                raise
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    raise ConfigError("write target must be a regular .toml file")
                chunks: list[bytes] = []
                while True:
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
            finally:
                os.close(fd)
        finally:
            os.close(dir_fd)
    normalized = b"".join(chunks).decode("utf-8").replace("\r\n", "\n")
    if "\r" in normalized:
        raise ConfigError("write target must not contain bare carriage-return (\\r) line endings")
    return normalized


HARD_LINK_UNSUPPORTED_ERRNOS = frozenset(
    code
    for name in ("EPERM", "EOPNOTSUPP", "EXDEV", "ENOTSUP", "ENOSYS")
    if (code := getattr(errno, name, None)) is not None
)


def write_all_fd(fd: int, data: bytes) -> None:
    view = memoryview(data)
    written = 0
    while written < len(data):
        written += os.write(fd, view[written:])


def create_temp_file_in_dir_fd(dir_fd: int, data: bytes, mode: int) -> tuple[str, int]:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    for _ in range(16):
        candidate = f".aec-{secrets.token_hex(8)}.tmp"
        try:
            fd = os.open(candidate, flags, mode, dir_fd=dir_fd)
        except FileExistsError:
            continue
        try:
            os.fchmod(fd, mode)
            write_all_fd(fd, data)
            os.fsync(fd)
        except BaseException:
            os.close(fd)
            try:
                os.unlink(candidate, dir_fd=dir_fd)
            except OSError:
                pass
            raise
        return candidate, fd
    raise OSError(errno.EEXIST, "could not create temporary file")


def atomic_write_text(
    path: Path | str,
    text: str,
    *,
    mode: int | None = None,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    create_only: bool = False,
    validated_root: Path | None = None,
    root_fd: int | None = None,
) -> None:
    data = text.encode("utf-8")
    with resolve_pinned_write_target(
        path,
        allowed_root=allowed_root,
        forbidden_write_roots=forbidden_write_roots,
        validated_root=validated_root,
        root_fd=root_fd,
    ) as (validated_path, resolved_root, active_root_fd):
        dir_fd, filename = open_parent_dir_fd_no_follow(validated_path, resolved_root, root_fd=active_root_fd)
        try:
            temp_name: str | None = None
            temp_fd: int | None = None
            try:
                if create_only:
                    target_mode = 0o644 if mode is None else mode
                    temp_name, temp_fd = create_temp_file_in_dir_fd(dir_fd, data, target_mode)
                    expected_stat = os.fstat(temp_fd)
                    try:
                        os.link(temp_name, filename, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
                    except OSError as exc:
                        if exc.errno in HARD_LINK_UNSUPPORTED_ERRNOS:
                            raise OSError(
                                exc.errno,
                                "atomic create-layer write requires hard-link support in the destination filesystem; otherwise fails without writing",
                            ) from exc
                        raise
                    linked_stat = os.lstat(filename, dir_fd=dir_fd)
                    if (linked_stat.st_dev, linked_stat.st_ino) != (expected_stat.st_dev, expected_stat.st_ino):
                        raise ConfigError("atomic create-layer target inode mismatch after hard link")
                else:
                    st = os.lstat(filename, dir_fd=dir_fd)
                    if stat.S_ISLNK(st.st_mode):
                        raise ConfigError("write target path must not traverse or target a symlink")
                    if not stat.S_ISREG(st.st_mode):
                        raise ConfigError("write target must be a regular .toml file")
                    target_mode = stat.S_IMODE(st.st_mode) if mode is None else mode
                    temp_name, temp_fd = create_temp_file_in_dir_fd(dir_fd, data, target_mode)
                    os.close(temp_fd)
                    temp_fd = None
                    os.replace(temp_name, filename, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                    temp_name = None
            finally:
                try:
                    if temp_fd is not None:
                        os.close(temp_fd)
                finally:
                    if temp_name is not None:
                        try:
                            os.unlink(temp_name, dir_fd=dir_fd)
                        except OSError:
                            pass
        finally:
            os.close(dir_fd)


def toml_key(key: str) -> str:
    if key and all(character.isascii() and (character.isalnum() or character in "_-") for character in key):
        return key
    return json.dumps(key)


def toml_value(value: JSONValue) -> str:
    if value is None:
        raise ConfigError("null TOML value")
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        items = [f"{toml_key(key)} = {toml_value(item)}" for key, item in sorted(value.items(), key=toml_item_sort_key)]
        if not items:
            return "{}"
        return "{ " + ", ".join(items) + " }"
    raise ConfigError("unsupported TOML value")


def toml_item_sort_key(item: tuple[str, Any]) -> tuple[int, str]:
    key, _value = item
    priorities = {
        "agent_equipment_config": 0,
        "layer": 0,
        "fragment_versions": 1,
    }
    return (priorities.get(key, 10), key)


def render_toml_document(document: dict[str, Any]) -> str:
    lines: list[str] = []

    def is_table_array(value: Any) -> bool:
        return isinstance(value, list) and bool(value) and all(isinstance(item, dict) for item in value)

    def render_table(path: list[str], table: dict[str, Any], *, header: str = "table") -> None:
        scalar_items = sorted(
            (
                (key, value)
                for key, value in table.items()
                if not isinstance(value, dict) and not is_table_array(value)
            ),
            key=toml_item_sort_key,
        )
        array_table_items = sorted(
            ((key, value) for key, value in table.items() if is_table_array(value)),
            key=toml_item_sort_key,
        )
        child_items = sorted(
            ((key, value) for key, value in table.items() if isinstance(value, dict)),
            key=toml_item_sort_key,
        )
        if path:
            if lines and lines[-1] != "\n":
                lines.append("\n")
            table_path = ".".join(toml_key(part) for part in path)
            if header == "array":
                lines.append(f"[[{table_path}]]\n")
            else:
                lines.append(f"[{table_path}]\n")
        for key, value in scalar_items:
            lines.append(f"{toml_key(key)} = {toml_value(value)}\n")
        for key, values in array_table_items:
            for value in values:
                render_table([*path, key], value, header="array")
        for key, value in child_items:
            render_table([*path, key], value)

    render_table([], document)
    return "".join(lines)


def migration_refusal(
    layer: Layer,
    fragment: SchemaFragment,
    *,
    from_version: int,
    reason: str,
    authority: str | None,
) -> dict[str, Any]:
    record = migration_apply_audit_record(
        layer,
        fragment,
        from_version=from_version,
        decision="refused",
        authority=authority,
        reason=reason,
    )
    return {
        "source": layer.path,
        "source_category": layer.category,
        "namespace": fragment.namespace,
        "from_version": from_version,
        "to_version": fragment.version,
        "reason": reason,
        "audit_record": record,
    }


def migration_apply_safety_refusal_reason(effective: dict[str, Any]) -> str | None:
    diagnostic_kinds = {item.get("kind") for item in effective.get("diagnostics", [])}
    if diagnostic_kinds & {"semantic conflict", "missing authority"}:
        return "effective Config Safety Status is unsafe"
    safety_status = effective["safety_status"]
    if safety_status not in {"stale", "usable"}:
        return f"effective Config Safety Status is {safety_status}"
    return None


def migration_apply(
    layer_paths: Iterable[Path | str],
    fragments: list[SchemaFragment],
    *,
    apply: bool = False,
    apply_authority: str | None = None,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    expected_root_identity: tuple[int, int] | None = None,
) -> dict[str, Any]:
    fragments = validate_registered_fragments(fragments)
    raw_paths = list(layer_paths)
    forbidden_roots = tuple(forbidden_write_roots)
    with contextlib.ExitStack() as stack:
        root_fd: int | None = None
        root_error: str | None = None
        raw_root_abs: Path | None = None
        canonical_root: Path | None = None
        validated_by_order: dict[int, tuple[Path | None, Path | None, str | None]] = {}
        pinned_snapshots_by_order: dict[int, str] = {}
        text_overrides_by_index: dict[int, str] = {}
        if apply:
            try:
                raw_root_abs, canonical_root = resolve_allowed_write_root(allowed_root)
                root_fd = stack.enter_context(
                    open_pinned_write_root(
                        canonical_root,
                        expected_root_identity=expected_root_identity,
                    )
                )
            except ConfigError as exc:
                if expected_root_identity is not None:
                    raise
                root_error = str(exc)
            for order, raw_path in enumerate(raw_paths):
                if root_error is not None or raw_root_abs is None or canonical_root is None or root_fd is None:
                    validated_by_order[order] = (
                        None,
                        None,
                        root_error or "allowed write root is invalid",
                    )
                    continue
                validated_target, resolved_root, target_error = validate_write_target_under_root_fd(
                    raw_path,
                    raw_root_abs=raw_root_abs,
                    resolved_root=canonical_root,
                    root_fd=root_fd,
                    forbidden_write_roots=forbidden_roots,
                )
                validated_by_order[order] = (validated_target, resolved_root, target_error)
                if target_error is None and validated_target is not None and resolved_root is not None:
                    try:
                        pinned_text = read_regular_text_no_follow(
                            validated_target,
                            validated_root=resolved_root,
                            root_fd=root_fd,
                        )
                    except FileNotFoundError as exc:
                        detail = exc.strerror or str(exc)
                        raise ConfigError(f"could not read {os.fspath(raw_path)}: {detail}") from exc
                    except (ConfigError, OSError, UnicodeDecodeError) as exc:
                        detail = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
                        validated_by_order[order] = (None, None, detail)
                    else:
                        text_overrides_by_index[order] = pinned_text
                        pinned_snapshots_by_order[order] = pinned_text
                elif target_error is not None and "forbidden root" in target_error:
                    ctx_target, ctx_root, ctx_err = validate_write_target_under_root_fd(
                        raw_path,
                        raw_root_abs=raw_root_abs,
                        resolved_root=canonical_root,
                        root_fd=root_fd,
                        forbidden_write_roots=(),
                    )
                    if ctx_err is None and ctx_target is not None and ctx_root is not None:
                        try:
                            text_overrides_by_index[order] = read_regular_text_no_follow(
                                ctx_target,
                                validated_root=ctx_root,
                                root_fd=root_fd,
                            )
                        except (ConfigError, OSError, UnicodeDecodeError):
                            pass
        source_snapshots: dict[Path, str] | None = None if apply else {}
        layers = load_layers(
            raw_paths,
            source_snapshots=source_snapshots,
            text_overrides_by_index=text_overrides_by_index if apply else None,
        )
        effective = effective_config_from_layers(layers, fragments, requested_behavior="mutation")
        accepted_migrations = migration_apply_candidate_keys(
            layers,
            fragments,
            apply=apply,
            apply_authority=apply_authority,
            target_errors_by_order={order: item[2] for order, item in validated_by_order.items()} if apply else None,
        )
        projected_effective = effective_config_from_layers(
            projected_migration_layers(layers, fragments, accepted_migrations=accepted_migrations),
            fragments,
            requested_behavior="mutation",
        )
        applications: list[dict[str, Any]] = []
        refusals: list[dict[str, Any]] = []
        audit_records: list[dict[str, Any]] = []
        pending_writes: dict[Path, dict[str, Any]] = {}
        for layer in layers:
            authorized, authority = migration_apply_authority(layers, apply_authority, layer)
            versions = fragment_versions(layer)
            validated_target, resolved_root, target_error = validated_by_order.get(
                layer.source_order, (None, None, None)
            )
            for fragment in fragments:
                source_version = versions.get(fragment.namespace)
                if source_version is None or source_version >= fragment.version:
                    continue
                migration = migration_for_version(fragment, source_version)
                reason: str | None = None
                if not layer.trusted:
                    reason = "source is not trusted for migration apply"
                elif layer.category not in MIGRATION_APPLY_SOURCE_CATEGORIES:
                    reason = "source category is not eligible for migration apply"
                elif apply and target_error is not None:
                    reason = target_error
                elif migration is None:
                    reason = "no registered migration for stale schema"
                elif (safety_reason := migration_apply_safety_refusal_reason(projected_effective)) is not None:
                    reason = safety_reason
                elif apply and not authorized:
                    reason = "missing migration apply authority"
                changes: list[dict[str, Any]] = []
                if reason is None and migration is not None:
                    changes, reason = migration_change_set(layer, fragment, migration, source_version)
                if reason is not None:
                    refusal = migration_refusal(
                        layer,
                        fragment,
                        from_version=source_version,
                        reason=reason,
                        authority=authority,
                    )
                    refusals.append(refusal)
                    audit_records.append(refusal["audit_record"])
                    continue
                decision = "authorized" if apply else "dry-run"
                record = migration_apply_audit_record(
                    layer,
                    fragment,
                    from_version=source_version,
                    decision=decision,
                    authority=authority,
                )
                application = {
                    "source": layer.path,
                    "source_layer": layer.name,
                    "source_category": layer.category,
                    "namespace": fragment.namespace,
                    "from_version": source_version,
                    "to_version": fragment.version,
                    "decision": decision,
                    "write_authorized": authorized,
                    "dry_run_would_write": not apply,
                    "write_performed": False,
                    "changes": changes,
                    "audit_record": record,
                }
                if apply:
                    assert validated_target is not None and resolved_root is not None
                    path = validated_target
                    staged = pending_writes.get(path)
                    original_text = pinned_snapshots_by_order[layer.source_order]
                    base_text = staged["text"] if staged is not None else original_text
                    next_text = render_migration_source_from_text(base_text, layer, fragment, migration)
                    if staged is None:
                        staged = {
                            "text": next_text,
                            "original_text": original_text,
                            "resolved_root": resolved_root,
                            "items": [],
                        }
                        pending_writes[path] = staged
                    else:
                        staged["text"] = next_text
                    staged["items"].append((application, layer, fragment, source_version, authority))
                    audit_records.append(record)
                else:
                    audit_records.append(record)
                applications.append(application)
        partial_application = False
        write_failures: list[dict[str, Any]] = []
        if apply and refusals:
            for staged in pending_writes.values():
                for application, _layer, _fragment, _source_version, _authority in staged["items"]:
                    application["decision"] = "blocked"
                    application["audit_record"]["decision"] = "blocked"
                    application["audit_record"]["result"] = "blocked by refusal"
        elif apply:
            for path, staged in pending_writes.items():
                try:
                    staged_root = staged["resolved_root"]
                    if (
                        read_regular_text_no_follow(path, validated_root=staged_root, root_fd=root_fd)
                        != staged["original_text"]
                    ):
                        raise ConfigError("source changed since migration planning")
                    atomic_write_text(path, staged["text"], validated_root=staged_root, root_fd=root_fd)
                except (ConfigError, OSError, UnicodeDecodeError) as exc:
                    partial_application = any(item["write_performed"] for item in applications)
                    failure = {
                        "source": path.as_posix(),
                        "reason": exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc),
                    }
                    write_failures.append(failure)
                    for application, _layer, _fragment, _source_version, _authority in staged["items"]:
                        application["decision"] = "write-failed"
                        application["write_failure"] = failure
                    break
                for application, layer, fragment, source_version, authority in staged["items"]:
                    application["decision"] = "applied"
                    application["write_performed"] = True
                    mutation_record = migration_apply_audit_record(
                        layer,
                        fragment,
                        from_version=source_version,
                        decision="applied",
                        authority=authority,
                        action="migration apply mutation",
                        result="applied",
                    )
                    application["mutation_audit_record"] = mutation_record
                    audit_records.append(mutation_record)
        return {
            "mode": "apply" if apply else "dry-run",
            "applied": any(application["write_performed"] for application in applications),
            "partial_application": partial_application,
            "applications": applications,
            "refusals": refusals,
            "write_failures": write_failures,
            "audit_records": audit_records,
            "effective_config": effective,
            "projected_effective_config": projected_effective,
        }


def secret_reference(value: JSONValue) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    kind = value.get("kind")
    name = value.get("name")
    if isinstance(kind, str) and kind in SECRET_REFERENCE_KINDS and isinstance(name, str):
        return {
            "kind": kind,
            "name": name,
            "scope": value.get("scope"),
            "required_for": value.get("required_for"),
            "resolution_status": "unresolved",
        }
    return None


def normalized_key(key: Any) -> str:
    return str(key).lower().replace("-", "_")


def secret_reference_candidate(value: JSONValue) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("kind"), str)
        and value.get("kind") in SECRET_REFERENCE_KINDS
    )


def secret_value_key(key: str) -> bool:
    normalized = normalized_key(key)
    return normalized in SECRET_VALUE_KEY_EXACT or normalized.endswith(SECRET_VALUE_KEY_SUFFIXES)


def direct_value_keys_in_secret_reference(value: JSONValue) -> list[str]:
    if not secret_reference_candidate(value) or not isinstance(value, dict):
        return []
    direct_keys: list[str] = []
    for key, item in value.items():
        normalized = normalized_key(key)
        if normalized in SECRET_REFERENCE_METADATA_KEYS:
            if isinstance(item, (dict, list)) and direct_secret_payload_value(item, secret_context=True):
                direct_keys.append(str(key))
            continue
        if (
            normalized in SECRET_VALUE_KEYS
            or secret_value_key(str(key))
            or nested_direct_secret_value(item, secret_context=True)
        ):
            direct_keys.append(str(key))
    return sorted(direct_keys)


def sensitive_key(key: str) -> bool:
    normalized = key.lower().replace("-", "_")
    return any(keyword in normalized for keyword in SENSITIVE_KEYWORDS)


def sensitive_path(path: Any) -> bool:
    if not isinstance(path, str):
        return False
    parts = path.replace("[", ".").replace("]", "").split(".")
    return any(sensitive_key(part) for part in parts)


def secret_value_path(path: Any) -> bool:
    if not isinstance(path, str):
        return False
    parts = path.replace("[", ".").replace("]", "").split(".")
    return any(secret_value_key(part) for part in parts)


def secret_context_path(path: Any) -> bool:
    if not isinstance(path, str):
        return False
    parts = path.replace("[", ".").replace("]", "").split(".")
    return any(normalized_key(part) in SECRET_CONTEXT_KEYS for part in parts)


def direct_secret_payload_value(value: JSONValue, *, secret_context: bool) -> bool:
    if isinstance(value, dict):
        return nested_direct_secret_value(value, secret_context=secret_context)
    if isinstance(value, list):
        return any(direct_secret_payload_value(item, secret_context=secret_context) for item in value)
    return value is not None


def nested_direct_secret_value(value: JSONValue, *, secret_context: bool = False) -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = normalized_key(key)
            key_is_secret_value = secret_value_key(str(key))
            child_secret_context = secret_context or key_is_secret_value or normalized in SECRET_CONTEXT_KEYS
            if (key_is_secret_value or (secret_context and normalized in SECRET_VALUE_KEYS)) and direct_secret_payload_value(
                item,
                secret_context=child_secret_context,
            ):
                return True
            if key_is_secret_value or (secret_context and normalized in SECRET_VALUE_KEYS):
                continue
            if nested_direct_secret_value(item, secret_context=child_secret_context):
                return True
    if isinstance(value, list):
        return any(nested_direct_secret_value(item, secret_context=secret_context) for item in value)
    return False


def direct_sensitive_value(value: JSONValue, path: str) -> bool:
    if secret_reference_candidate(value):
        return bool(direct_value_keys_in_secret_reference(value))
    if secret_value_path(path) or secret_context_path(path):
        return direct_secret_payload_value(value, secret_context=True)
    return nested_direct_secret_value(value)


def redacted_if_direct_secret(value: JSONValue, path: str) -> JSONValue:
    return REDACTED if direct_sensitive_value(value, path) else value


def secret_boundary_violation_diagnostic(
    path: str,
    layer: Layer | None,
    *,
    keys: list[str] | None = None,
) -> Diagnostic:
    evidence: dict[str, Any] = {"redaction_status": "blocked_direct_secret_value"}
    if keys:
        evidence["direct_value_keys"] = keys
    return diagnostic(
        "secret boundary violation",
        path,
        "secret values must be represented as provider-owned secret references",
        layer,
        evidence=evidence,
    )


def redact_for_cli(value: Any, path: tuple[str, ...] = (), *, sensitive_context: bool = False) -> Any:
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        entry_path_sensitive = any(sensitive_path(value.get(key)) for key in ("path", "from", "to"))
        child_sensitive_context = sensitive_context or entry_path_sensitive
        secret_reference_shape = secret_reference_candidate(value)
        for key, item in value.items():
            key_text = str(key)
            child_path = (*path, key_text)
            if key_text == "name" and (secret_reference_shape or (path and path[-1] == "secret_reference")):
                redacted[key] = REDACTED
            elif key_text in {"before", "after", "value", "blocked_value"} and child_sensitive_context and not isinstance(item, (dict, list)):
                redacted[key] = REDACTED
            elif key_text == "value" and any(sensitive_key(part) for part in path) and not isinstance(item, (dict, list)):
                redacted[key] = REDACTED
            elif sensitive_key(key_text) and not isinstance(item, (dict, list)):
                redacted[key] = REDACTED
            else:
                redacted[key] = redact_for_cli(item, child_path, sensitive_context=child_sensitive_context)
        return redacted
    if isinstance(value, list):
        list_sensitive = sensitive_context or any(sensitive_key(part) for part in path)
        return [
            REDACTED if list_sensitive and not isinstance(item, (dict, list)) else redact_for_cli(item, (*path, "[]"), sensitive_context=list_sensitive)
            for item in value
        ]
    return value


def diffable_wrapped_value(wrapped: dict[str, Any]) -> JSONValue | dict[str, Any] | object:
    if "secret_reference" in wrapped:
        return {"secret_reference": wrapped["secret_reference"]}
    return wrapped.get("value")


def effective_section(payload: Any, label: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ConfigError(f"{label}: config-diff input must be a JSON object")
    section = payload.get("effective", payload)
    if not isinstance(section, dict):
        raise ConfigError(f"{label}: effective must be a JSON object")
    return section


def namespace_section(layer: Layer, namespace: str) -> dict[str, Any]:
    section = layer.data.get(namespace, {})
    if not isinstance(section, dict):
        raise ConfigError(f"{layer.path}: {namespace} must be a table")
    return section


def diff_namespace_fields(effective: dict[str, Any], namespace: str, label: str) -> dict[str, Any]:
    fields = effective.get(namespace, {})
    if not isinstance(fields, dict):
        raise ConfigError(f"{label}: effective.{namespace} must be a JSON object")
    return fields


def diff_field_value(fields: dict[str, Any], field_name: str, label: str, namespace: str) -> JSONValue | dict[str, Any] | object:
    if field_name not in fields:
        return MISSING
    wrapped = fields[field_name]
    if not isinstance(wrapped, dict):
        raise ConfigError(f"{label}: effective.{namespace}.{field_name} must be a JSON object")
    return diffable_wrapped_value(wrapped)


def public_diff_value(value: JSONValue | dict[str, Any] | object) -> JSONValue | dict[str, Any]:
    if value is MISSING:
        return dict(ABSENT)
    return value


def config_diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    changes: list[dict[str, Any]] = []
    before_effective = effective_section(before, "before")
    after_effective = effective_section(after, "after")
    namespaces = sorted(set(before_effective) | set(after_effective))
    for namespace in namespaces:
        before_fields = diff_namespace_fields(before_effective, namespace, "before")
        after_fields = diff_namespace_fields(after_effective, namespace, "after")
        for field_name in sorted(set(before_fields) | set(after_fields)):
            before_value = diff_field_value(before_fields, field_name, "before", namespace)
            after_value = diff_field_value(after_fields, field_name, "after", namespace)
            if before_value != after_value:
                changes.append(
                    {
                        "path": f"{namespace}.{field_name}",
                        "before": public_diff_value(before_value),
                        "after": public_diff_value(after_value),
                    }
                )
    diff: dict[str, Any] = {"changes": changes}
    if before.get("safety_status") != after.get("safety_status"):
        diff["status_change"] = {"before": before.get("safety_status"), "after": after.get("safety_status")}
    if before.get("diagnostics", []) != after.get("diagnostics", []):
        diff["diagnostic_changes"] = {"before": before.get("diagnostics", []), "after": after.get("diagnostics", [])}
    return diff


def load_plain_handoff_layers(paths: Iterable[Path]) -> tuple[list[Layer], list[dict[str, Any]]]:
    layers: list[Layer] = []
    summaries: list[dict[str, Any]] = []
    for index, path in enumerate(paths):
        document = load_toml(path)
        layer = Layer(
            name="session overrides",
            category="session override",
            path=path.as_posix(),
            precedence=LAYER_PRECEDENCE.index("session overrides"),
            source_order=10_000 + index,
            data=document,
            metadata={"plain_handoff": True},
            trusted=True,
        )
        layers.append(layer)
        summaries.append({"source": path.as_posix(), "promoted_to": "session overrides", "category": "session override"})
    return layers, summaries


def lock_precedes_layer(lock: PolicyLock, layer: Layer) -> bool:
    return (
        layer.precedence > lock.layer.precedence
        or (layer.precedence == lock.layer.precedence and layer.source_order > lock.layer.source_order)
    )


def lock_blocks_layer(lock: PolicyLock, layer: Layer, requested_behavior: str) -> bool:
    return (
        lock.required_for in {requested_behavior, "always"}
        and (lock.non_overridable or lock.authority is not None)
        and lock_precedes_layer(lock, layer)
    )


def blocked_override_diagnostic(
    path: str,
    layer: Layer,
    lock: PolicyLock,
    candidate: JSONValue,
    *,
    redact_blocked_value: bool = False,
) -> Diagnostic:
    lock_reason = "non-overridable" if lock.non_overridable else f"authority-gated {lock.authority!r}"
    return diagnostic(
        "blocked override",
        path,
        f"{layer.name} cannot override {lock_reason} value from {lock.layer.name}",
        layer,
        evidence={
            "blocked_value": REDACTED if redact_blocked_value else redacted_if_direct_secret(candidate, path),
            "blocked_by": {
                "layer": lock.layer.name,
                "source": lock.layer.path,
            },
        },
    )


def authority_is_usable(layers: list[Layer], authority: str, required_by: PolicyLock) -> bool:
    for layer in layers:
        if not layer.trusted:
            continue
        if layer.precedence > required_by.layer.precedence:
            continue
        if layer.precedence == required_by.layer.precedence and layer.source_order > required_by.layer.source_order:
            continue
        authority_table = layer.metadata.get("authority", {})
        if isinstance(authority_table, dict) and authority_table.get(authority) == "usable":
            return True
    return False


def untrusted_authority_diagnostics(layers: list[Layer], authority: str) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    for layer in layers:
        if layer.trusted:
            continue
        authority_table = layer.metadata.get("authority", {})
        if isinstance(authority_table, dict) and authority_table.get(authority) == "usable":
            diagnostics.append(
                diagnostic(
                    "untrusted source",
                    f"agent_equipment_config.authority.{authority}",
                    f"{layer.name} is not trusted to authorize mutation",
                    layer,
                    evidence={"authority": authority},
                )
            )
    return diagnostics


def dedupe_diagnostics(diagnostics: list[Diagnostic]) -> list[Diagnostic]:
    deduped: list[Diagnostic] = []
    seen: set[tuple[str, str, str, str | None, str | None, str]] = set()
    for item in diagnostics:
        evidence_key = json.dumps(item.evidence, sort_keys=True)
        key = (item.kind, item.path, item.detail, item.layer, item.source, evidence_key)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def enforcement_projection(safety_status: str, requested_behavior: str) -> dict[str, Any]:
    classification = "blocking" if requested_behavior == "mutation" and safety_status != "usable" else "advisory"
    return {
        "requested_behavior": requested_behavior,
        "classification": classification,
        "enforced_by_harness": False,
    }


def sorted_unique(values: Iterable[Any]) -> list[str]:
    unique: dict[str, None] = {}
    for value in values:
        unique[str(value)] = None
    return sorted(unique)


def list_or_empty(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def fallback_for_behavior(requested_behavior: str) -> str:
    return "advisory dry-run" if requested_behavior == "mutation" else "none"


def consumer_action_decision(
    effective: dict[str, Any],
    *,
    equipment: str,
    requested_behavior: str,
    required_capabilities: Iterable[str] = (),
    supported_capabilities: Iterable[str] = (),
    warning_diagnostic_kinds: Iterable[str] = ("deprecated field",),
) -> dict[str, Any]:
    diagnostics = list_or_empty(effective.get("diagnostics", []))
    migration_previews = list_or_empty(effective.get("migration_previews", []))
    projection_value = effective.get("enforcement_projection", {})
    projection = projection_value if isinstance(projection_value, dict) else {}
    required = sorted_unique(required_capabilities)
    supported = sorted_unique(supported_capabilities)
    supported_set = set(supported)
    unsupported = [capability for capability in required if capability not in supported_set]
    evidence = {
        "safety_status": effective.get("safety_status"),
        "enforcement_projection": projection,
        "diagnostics": diagnostics,
        "migration_previews": migration_previews,
        "required_capabilities": required,
        "supported_capabilities": supported,
        "unsupported_capabilities": unsupported,
    }
    projection_blocking = projection.get("classification") == "blocking"
    safety_blocking = requested_behavior == "mutation" and effective.get("safety_status") != "usable"
    if projection_blocking or safety_blocking:
        diagnostic_kinds = sorted_unique(
            item.get("kind")
            for item in diagnostics
            if isinstance(item, dict) and item.get("kind") is not None
        )
        source = "effective_config.enforcement_projection" if projection_blocking else "effective_config.safety_status"
        reason = (
            "enforcement projection classified requested behavior as blocking"
            if projection_blocking
            else "effective Config Safety Status is not usable for mutation"
        )
        if diagnostic_kinds:
            reason = f"{reason}: {', '.join(diagnostic_kinds)}"
        return {
            "equipment": equipment,
            "requested_behavior": requested_behavior,
            "state": "blocking",
            "source": source,
            "reason": reason,
            "fallback": fallback_for_behavior(requested_behavior),
            "evidence": evidence,
        }
    if unsupported:
        return {
            "equipment": equipment,
            "requested_behavior": requested_behavior,
            "state": "unsupported",
            "source": "consumer.required_capabilities",
            "reason": f"required capability unavailable: {', '.join(unsupported)}",
            "fallback": fallback_for_behavior(requested_behavior),
            "evidence": evidence,
        }
    warning_kind_set = set(warning_diagnostic_kinds)
    warnings = sorted_unique(
        item.get("kind")
        for item in diagnostics
        if isinstance(item, dict) and item.get("kind") in warning_kind_set
    )
    if migration_previews:
        warnings = sorted_unique([*warnings, "migration preview"])
    if warnings:
        return {
            "equipment": equipment,
            "requested_behavior": requested_behavior,
            "state": "warning",
            "source": "effective_config.diagnostics",
            "reason": ", ".join(warnings),
            "fallback": "none",
            "evidence": evidence,
        }
    if requested_behavior == "mutation":
        return {
            "equipment": equipment,
            "requested_behavior": requested_behavior,
            "state": "allowed",
            "source": "effective_config.safety_status",
            "reason": "effective Config Safety Status is usable",
            "fallback": "none",
            "evidence": evidence,
        }
    return {
        "equipment": equipment,
        "requested_behavior": requested_behavior,
        "state": "advisory",
        "source": "requested_behavior",
        "reason": "read-only or dry-run behavior",
        "fallback": "none",
        "evidence": evidence,
    }


def evaluate_consumer_config(
    layer_paths: list[Path],
    fragments: list[SchemaFragment],
    *,
    equipment: str,
    requested_behavior: str,
    plain_handoff_paths: list[Path] | None = None,
    required_capabilities: Iterable[str] = (),
    supported_capabilities: Iterable[str] = (),
    warning_diagnostic_kinds: Iterable[str] = ("deprecated field",),
) -> dict[str, Any]:
    effective = effective_config(
        layer_paths,
        fragments,
        requested_behavior=requested_behavior,
        plain_handoff_paths=plain_handoff_paths,
    )
    return {
        "equipment": equipment,
        "requested_behavior": requested_behavior,
        "effective_config": effective,
        "consumer_action_decision": consumer_action_decision(
            effective,
            equipment=equipment,
            requested_behavior=requested_behavior,
            required_capabilities=required_capabilities,
            supported_capabilities=supported_capabilities,
            warning_diagnostic_kinds=warning_diagnostic_kinds,
        ),
    }


def onboarding_status(shared_config_present: bool, onboarding_state: str, safety_status: str) -> str:
    if onboarding_state not in ONBOARDING_STATES:
        raise ConfigError(f"unknown onboarding state {onboarding_state!r}")
    if safety_status not in FIRST_RUN_ONBOARDING_STATUSES:
        raise ConfigError(f"unknown Config Safety Status {safety_status!r}")
    if not shared_config_present:
        return "missing_shared_config"
    if onboarding_state == "restart":
        return "restart_ready"
    if onboarding_state == "interrupted":
        if safety_status == "usable":
            return "interrupted_complete"
        if safety_status in BLOCKED_CONFIG_SAFETY_STATUSES:
            return "blocked_config"
        return "interrupted_partial"
    if onboarding_state == "resume":
        if safety_status == "usable":
            return "resumed_complete"
        if safety_status in BLOCKED_CONFIG_SAFETY_STATUSES:
            return "blocked_config"
        return "resume_needs_input"
    return FIRST_RUN_ONBOARDING_STATUSES[safety_status]


def partial_config_from_effective(effective: dict[str, Any], fragments: list[SchemaFragment], diagnostics: list[dict[str, Any]]) -> dict[str, Any]:
    sections: dict[str, Any] = {}
    invalid_schema_diagnostics = [
        item
        for item in diagnostics
        if item.get("kind") == "schema conflict" and "missing required" not in str(item.get("detail", ""))
    ]
    for fragment in fragments:
        effective_section = effective.get(fragment.namespace, {})
        def is_missing_required(wrapped: Any, field_spec: FieldSpec) -> bool:
            return (
                field_spec.required
                and (
                    not isinstance(wrapped, dict)
                    or (wrapped.get("value") is None and "secret_reference" not in wrapped)
                )
            )

        missing_required = sorted(
            field_name
            for field_name, field_spec in fragment.fields.items()
            if is_missing_required(effective_section.get(field_name), field_spec)
        )
        fields: dict[str, Any] = {}
        for field_name, field_spec in fragment.fields.items():
            wrapped = effective_section.get(field_name, {})
            if isinstance(wrapped, dict):
                layer = wrapped.get("layer", "schema default")
                presence_value = wrapped.get("secret_reference", wrapped.get("value"))
            else:
                layer = "missing"
                presence_value = None
            field = {
                "presence": "missing" if field_spec.required and presence_value is None else "present",
                "layer": layer,
            }
            if isinstance(wrapped, dict) and "secret_reference" in wrapped:
                field["secret_reference"] = wrapped["secret_reference"]
            else:
                field["value"] = presence_value
            fields[field_name] = field
        sections[fragment.namespace] = {
            "status": "partial" if missing_required else "complete",
            "missing_required": missing_required,
            "fields": fields,
        }
    return {
        "schema_valid": not invalid_schema_diagnostics,
        "unsafe_write_modes": "blocked" if any(section["missing_required"] for section in sections.values()) else "available",
        "sections": sections,
    }


def empty_partial_config(fragments: list[SchemaFragment]) -> dict[str, Any]:
    sections = {
        fragment.namespace: {
            "status": "partial",
            "missing_required": sorted(field_name for field_name, field_spec in fragment.fields.items() if field_spec.required),
            "fields": {
                field_name: {
                    "presence": "missing" if field_spec.required else "present",
                    "value": field_spec.default,
                    "layer": "schema default",
                }
                for field_name, field_spec in fragment.fields.items()
            },
        }
        for fragment in fragments
    }
    return {
        "schema_valid": True,
        "unsafe_write_modes": "blocked",
        "sections": sections,
    }


def discovery_proposals(layers: list[Layer]) -> list[dict[str, Any]]:
    categories = [
        "committed durable config",
        "local-only operator config",
        "checkout-local state",
        "generated cache or state",
        "secret reference source",
        "session override",
    ]
    found_by_category: dict[str, list[Layer]] = {category: [] for category in categories}
    for layer in layers:
        if layer.category in found_by_category:
            found_by_category[layer.category].append(layer)
    proposals: list[dict[str, Any]] = []
    for category in categories:
        found_layers = found_by_category[category]
        proposals.append(
            {
                "source_category": category,
                "status": "found" if found_layers else "proposed",
                "layers": [
                    {"name": layer.name, "source": layer.path}
                    for layer in found_layers
                ],
                "path_owner": "harness or equipment projection",
                **SOURCE_CATEGORY_LOAD_CONTRACT[category],
            }
        )
    return proposals


def revision_plan(fragments: list[SchemaFragment], revise_sections: list[str] | None) -> dict[str, Any]:
    requested = sorted(set(revise_sections or []))
    namespaces = sorted(fragment.namespace for fragment in fragments)
    unknown = [namespace for namespace in requested if namespace not in namespaces]
    if unknown:
        raise ConfigError(f"unknown revise section(s): {', '.join(unknown)}")
    selected = [namespace for namespace in requested if namespace in namespaces]
    return {
        "selected_sections": selected,
        "unselected_sections": [namespace for namespace in namespaces if namespace not in selected],
        "preserve_unselected_sections": bool(requested),
    }


@dataclass(frozen=True)
class FieldSecretEvaluation:
    reference: dict[str, Any] | None
    direct_secret_keys: list[str]
    direct_secret_value: bool
    valid_secret_reference: bool


def evaluate_field_secret_boundary(
    path: str,
    value: JSONValue,
    field_spec: FieldSpec,
    *,
    unresolved_conflict: bool = False,
) -> FieldSecretEvaluation:
    reference = secret_reference(value)
    direct_secret_keys = direct_value_keys_in_secret_reference(value)
    strict_secret_reference_violation = (
        (field_spec.type == "object" or field_spec.secret_reference)
        and authoring_secret_reference_violation(path, value, field_spec=field_spec)
    )
    direct_secret_value = not unresolved_conflict and (
        strict_secret_reference_violation
        or (bool(direct_secret_keys) if secret_reference_candidate(value) else direct_sensitive_value(value, path))
    )
    return FieldSecretEvaluation(
        reference=reference,
        direct_secret_keys=direct_secret_keys,
        direct_secret_value=direct_secret_value,
        valid_secret_reference=reference is not None and not direct_secret_value,
    )


def effective_config_from_layers(
    layers: list[Layer],
    fragments: list[SchemaFragment],
    *,
    requested_behavior: str,
    plain_handoffs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    fragments = validate_registered_fragments(fragments)
    layers = sorted(layers, key=lambda layer: (layer.precedence, layer.source_order))
    plain_handoffs = plain_handoffs or []
    locks_by_layer = [policy_locks(layer) for layer in layers]
    effective: dict[str, dict[str, Any]] = {}
    diagnostics: list[Diagnostic] = []
    migration_previews: list[dict[str, Any]] = []
    for fragment in fragments:
        namespace_values: dict[str, Any] = {}
        plain_values: dict[str, JSONValue] = {}
        present_secret_refs: set[str] = set()
        blocked_secret_fields: set[str] = set()
        for field_name, field_spec in fragment.fields.items():
            value = field_spec.default
            source_layer: Layer | None = None
            active_lock: PolicyLock | None = None
            values_by_precedence: dict[int, tuple[JSONValue, Layer]] = {}
            conflicted_precedences: set[int] = set()
            path = f"{fragment.namespace}.{field_name}"
            for layer, locks in zip(layers, locks_by_layer, strict=True):
                candidate_lock = locks.get((fragment.namespace, field_name))
                if candidate_lock is not None and (
                    active_lock is None
                    or candidate_lock.layer.precedence < active_lock.layer.precedence
                ):
                    active_lock = candidate_lock
                section = namespace_section(layer, fragment.namespace)
                if field_name not in section:
                    continue
                candidate = section[field_name]
                prior_value = values_by_precedence.get(layer.precedence)
                if prior_value is not None and prior_value[0] != candidate:
                    lock_blocks_candidate = active_lock is not None and lock_blocks_layer(active_lock, layer, requested_behavior)
                    diagnostics.append(
                        diagnostic(
                            "same-precedence collision",
                            path,
                            f"{layer.name} has multiple values at the same precedence",
                            layer,
                        )
                    )
                    if lock_blocks_candidate:
                        blocked_candidate_secret = evaluate_field_secret_boundary(
                            path,
                            candidate,
                            field_spec,
                        ).direct_secret_value
                        if blocked_candidate_secret:
                            diagnostics.append(secret_boundary_violation_diagnostic(path, layer))
                        diagnostics.append(
                            blocked_override_diagnostic(
                                path,
                                layer,
                                active_lock,
                                candidate,
                                redact_blocked_value=blocked_candidate_secret,
                            )
                        )
                    elif not (
                        active_lock is not None
                        and active_lock.required_for in {requested_behavior, "always"}
                        and active_lock.layer.precedence < layer.precedence
                    ):
                        value = None
                        source_layer = None
                    conflicted_precedences.add(layer.precedence)
                    continue
                values_by_precedence[layer.precedence] = (candidate, layer)
                if layer.precedence in conflicted_precedences:
                    continue
                if active_lock is not None and lock_blocks_layer(active_lock, layer, requested_behavior):
                    blocked_candidate_secret = evaluate_field_secret_boundary(
                        path,
                        candidate,
                        field_spec,
                    ).direct_secret_value
                    if blocked_candidate_secret:
                        diagnostics.append(secret_boundary_violation_diagnostic(path, layer))
                    diagnostics.append(
                        blocked_override_diagnostic(
                            path,
                            layer,
                            active_lock,
                            candidate,
                            redact_blocked_value=blocked_candidate_secret,
                        )
                    )
                    continue
                value = candidate
                source_layer = layer
            if active_lock is not None and active_lock.required_for in {requested_behavior, "always"} and active_lock.authority:
                diagnostics.extend(untrusted_authority_diagnostics(layers, active_lock.authority))
                if not authority_is_usable(layers, active_lock.authority, active_lock):
                    diagnostics.append(
                        diagnostic(
                            "missing authority",
                            path,
                            f"missing usable authority {active_lock.authority!r} for {active_lock.required_for}",
                            active_lock.layer,
                            evidence={"authority": active_lock.authority, "required_for": active_lock.required_for},
                        )
                    )
            unresolved_conflict = value is None and bool(conflicted_precedences)
            if value is None and field_spec.required and not unresolved_conflict:
                diagnostics.append(diagnostic("schema conflict", path, "missing required value", source_layer))
            if not unresolved_conflict:
                diagnostics.extend(validate_field(value, field_spec, path, source_layer))
            secret_eval = evaluate_field_secret_boundary(
                path,
                value,
                field_spec,
                unresolved_conflict=unresolved_conflict,
            )
            reference = secret_eval.reference
            direct_secret_keys = secret_eval.direct_secret_keys
            direct_secret_value = secret_eval.direct_secret_value
            if direct_secret_value:
                blocked_secret_fields.add(field_name)
                diagnostics.append(
                    secret_boundary_violation_diagnostic(
                        path,
                        source_layer,
                        keys=direct_secret_keys,
                    )
                )
            if secret_eval.valid_secret_reference:
                present_secret_refs.add(field_name)
            plain_values[field_name] = (
                None
                if (reference is not None or (field_spec.secret_reference and direct_secret_value))
                else value
            )
            wrapped_value = {
                "value": value,
                "source": source_layer.path if source_layer else "schema default",
                "layer": source_layer.name if source_layer else "schema default",
            }
            if secret_eval.valid_secret_reference:
                wrapped_value.pop("value", None)
                wrapped_value["secret_reference"] = reference
            elif reference is not None and direct_secret_keys:
                wrapped_value.pop("value", None)
                reference = {
                    key: item
                    for key, item in reference.items()
                    if key not in direct_secret_keys
                }
                wrapped_value["secret_reference"] = reference
            elif direct_secret_value:
                wrapped_value["value"] = REDACTED
                wrapped_value["redaction_status"] = "blocked_direct_secret_value"
            namespace_values[field_name] = wrapped_value
        for layer in layers:
            if not layer.trusted and fragment.namespace in layer.data and requested_behavior == "mutation":
                diagnostics.append(diagnostic("untrusted source", fragment.namespace, f"{layer.name} is not trusted for mutation", layer))
            versions = fragment_versions(layer)
            if fragment.namespace in versions and versions[fragment.namespace] < fragment.version:
                diagnostics.append(diagnostic("stale schema", fragment.namespace, f"source version {versions[fragment.namespace]} is older than schema version {fragment.version}", layer))
                migration_previews.extend(migration_previews_for_layer(layer, fragment))
            elif fragment.namespace in versions and versions[fragment.namespace] > fragment.version:
                diagnostics.append(
                    diagnostic(
                        "schema conflict",
                        fragment.namespace,
                        f"source version {versions[fragment.namespace]} is newer than schema version {fragment.version}",
                        layer,
                    )
                )
        for validator in fragment.semantic_validators:
            diagnostics.extend(validator(plain_values, requested_behavior))
        if fragment.semantic_rules:
            rule_values = {
                key: (None if key in blocked_secret_fields else item)
                for key, item in plain_values.items()
            }
            diagnostics.extend(
                evaluate_declarative_semantic_rules(
                    fragment,
                    rule_values,
                    requested_behavior,
                    present_secret_refs=present_secret_refs,
                )
            )
        effective[fragment.namespace] = namespace_values
    diagnostics = dedupe_diagnostics(diagnostics)
    safety_status = safety_status_from_diagnostics(diagnostics, requested_behavior=requested_behavior)
    return {
        "safety_status": safety_status,
        "effective": effective,
        "diagnostics": [asdict(item) for item in diagnostics],
        "migration_previews": migration_previews,
        "plain_handoffs": plain_handoffs,
        "enforcement_projection": enforcement_projection(safety_status, requested_behavior),
    }


def config_onboarding_plan(
    layer_paths: list[Path],
    fragments: list[SchemaFragment],
    *,
    requested_behavior: str,
    plain_handoff_paths: list[Path] | None = None,
    shared_config_present: bool = True,
    onboarding_state: str = "first-run",
    revise_sections: list[str] | None = None,
) -> dict[str, Any]:
    fragments = validate_registered_fragments(fragments)
    if onboarding_state not in ONBOARDING_STATES:
        raise ConfigError(f"unknown onboarding state {onboarding_state!r}")
    if not shared_config_present:
        if layer_paths or plain_handoff_paths:
            raise ConfigError("shared Config is absent; omit layer and plain handoff paths")
        return {
            "onboarding_status": "missing_shared_config",
            "effective_config": None,
            "partial_config": empty_partial_config(fragments),
            "handoff_behavior": {
                "plain_handoff": "required",
                "mutation_capable_behavior": "blocked",
                "reason": "shared Config equipment is absent",
            },
            "discovery_proposals": discovery_proposals([]),
            "revision_plan": revision_plan(fragments, revise_sections),
            "authoring_roles": authoring_roles(),
        }
    layers = load_layers(layer_paths)
    handoff_layers, plain_handoffs = load_plain_handoff_layers(plain_handoff_paths or [])
    all_layers = sorted([*layers, *handoff_layers], key=lambda layer: (layer.precedence, layer.source_order))
    effective = effective_config_from_layers(
        all_layers,
        fragments,
        requested_behavior=requested_behavior,
        plain_handoffs=plain_handoffs,
    )
    partial = partial_config_from_effective(effective["effective"], fragments, effective["diagnostics"])
    mutation_allowed = effective["safety_status"] == "usable"
    return {
        "onboarding_status": onboarding_status(shared_config_present, onboarding_state, effective["safety_status"]),
        "effective_config": effective,
        "partial_config": {
            **partial,
            "unsafe_write_modes": "available" if mutation_allowed else "blocked",
        },
        "handoff_behavior": {
            "plain_handoff": "optional" if mutation_allowed else "available",
            "mutation_capable_behavior": "allowed" if mutation_allowed else "blocked",
            "reason": "effective Config Safety Status is usable" if mutation_allowed else "effective Config Safety Status is not usable",
        },
        "discovery_proposals": discovery_proposals(all_layers),
        "revision_plan": revision_plan(fragments, revise_sections),
        "authoring_roles": authoring_roles(),
    }


def authoring_roles() -> list[dict[str, str]]:
    return [
        {
            "role": "Smith",
            "responsibility": "define schema fragments, defaults, semantic validators, and policy gates for the equipment namespace",
        },
        {
            "role": "Wielder",
            "responsibility": "supply local, checkout, or session values without weakening committed policy authority",
        },
    ]


def read_config_text(path: Path | str) -> str:
    raw_text = os.fspath(path)
    if "\x00" in raw_text:
        raise ConfigError("config path must not contain NUL bytes")
    path_obj = Path(raw_text) if not isinstance(path, Path) else path
    try:
        return path_obj.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        detail = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        raise ConfigError(f"could not read {raw_text}: {detail}") from exc


def parse_toml_text(path: Path | str, text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"could not parse {path}: {exc}") from exc


def load_toml(path: Path | str) -> dict[str, Any]:
    return parse_toml_text(path, read_config_text(path))


def load_layers(
    paths: Iterable[Path | str],
    *,
    source_snapshots: dict[Path, str] | None = None,
    text_overrides_by_index: dict[int, str] | None = None,
) -> list[Layer]:
    ordered_paths = list(paths)
    layers: list[Layer] = []
    for index, raw_path in enumerate(ordered_paths):
        raw_text = os.fspath(raw_path)
        if "\x00" in raw_text:
            raise ConfigError("config path must not contain NUL bytes")
        path = raw_path if isinstance(raw_path, Path) else Path(raw_text)
        if text_overrides_by_index is not None and index in text_overrides_by_index:
            text = text_overrides_by_index[index]
            document = parse_toml_text(path, text)
        elif source_snapshots is not None:
            text = read_config_text(path)
            source_snapshots[path.resolve()] = text
            document = parse_toml_text(path, text)
        else:
            document = load_toml(path)
        root_metadata = document.get("agent_equipment_config", {})
        if not isinstance(root_metadata, dict):
            raise ConfigError(f"{path}: agent_equipment_config must be a table")
        layer_metadata = root_metadata.get("layer", {})
        if not isinstance(layer_metadata, dict):
            raise ConfigError(f"{path}: agent_equipment_config.layer must be a table")
        name = layer_metadata.get("name")
        category = layer_metadata.get("category")
        if name not in LAYER_PRECEDENCE:
            raise ConfigError(f"{path}: unknown layer name {name!r}")
        if category not in SOURCE_CATEGORIES:
            raise ConfigError(f"{path}: unknown source category {category!r}")
        trusted = layer_metadata.get("trusted", True)
        if not isinstance(trusted, bool):
            raise ConfigError(f"{path}: agent_equipment_config.layer.trusted must be a boolean")
        data = {
            key: value
            for key, value in document.items()
            if key != "agent_equipment_config"
        }
        layers.append(
            Layer(
                name=name,
                category=category,
                path=path.as_posix(),
                precedence=LAYER_PRECEDENCE.index(name),
                source_order=index,
                data=data,
                metadata=root_metadata,
                trusted=trusted,
            )
        )
    return sorted(layers, key=lambda layer: (layer.precedence, layer.source_order))


def effective_config(
    layer_paths: list[Path],
    fragments: list[SchemaFragment],
    *,
    requested_behavior: str,
    plain_handoff_paths: list[Path] | None = None,
) -> dict[str, Any]:
    handoff_layers, plain_handoffs = load_plain_handoff_layers(plain_handoff_paths or [])
    layers = [*load_layers(layer_paths), *handoff_layers]
    return effective_config_from_layers(
        layers,
        fragments,
        requested_behavior=requested_behavior,
        plain_handoffs=plain_handoffs,
    )


def safety_status_from_diagnostics(diagnostics: list[Diagnostic], *, requested_behavior: str) -> str:
    # Reserved for API symmetry with enforcement projection decisions.
    _ = requested_behavior
    kinds = {item.kind for item in diagnostics}
    # Precedence is intentional: structural conflicts first, then incomplete schema,
    # then provenance/version hazards, then semantic unsafety.
    if "blocked override" in kinds or "same-precedence collision" in kinds:
        return "conflicted"
    if "schema conflict" in kinds and any("missing required" in item.detail for item in diagnostics):
        return "incomplete"
    if "schema conflict" in kinds:
        return "conflicted"
    if "untrusted source" in kinds:
        return "untrusted"
    if "stale schema" in kinds:
        return "stale"
    if "semantic conflict" in kinds or "missing authority" in kinds or "secret boundary violation" in kinds:
        return "unsafe"
    return "usable"


ISSUE_TRACKER_OPS_LABEL_AXIS_CARDINALITIES = {"exactly_one", "at_most_one", "prefer_one"}


def issue_tracker_ops_label_axis_diagnostics(values: dict[str, Any], requested_behavior: str) -> list[Diagnostic]:
    # Reserved for future behavior-specific policy gates; label axis shape is
    # required for both advisory explanation and mutation preflight.
    _ = requested_behavior
    axes = values.get("label_axes")
    if axes is None:
        return []
    if not isinstance(axes, list):
        return []
    diagnostics: list[Diagnostic] = []
    seen_names: set[str] = set()
    seen_labels: dict[str, str] = {}
    for index, axis in enumerate(axes):
        if not isinstance(axis, dict):
            diagnostics.append(
                Diagnostic("semantic conflict", "issue_tracker_ops.label_axes", f"axis {index} must be a table")
            )
            continue
        name = axis.get("name")
        if not isinstance(name, str) or not name:
            diagnostics.append(
                Diagnostic("semantic conflict", "issue_tracker_ops.label_axes", f"axis {index} name must be a non-empty string")
            )
        elif name in seen_names:
            diagnostics.append(
                Diagnostic("semantic conflict", "issue_tracker_ops.label_axes", f"axis {name!r} is duplicated")
            )
        else:
            seen_names.add(name)
        cardinality = axis.get("cardinality")
        if cardinality not in ISSUE_TRACKER_OPS_LABEL_AXIS_CARDINALITIES:
            diagnostics.append(
                Diagnostic(
                    "semantic conflict",
                    "issue_tracker_ops.label_axes",
                    f"axis {name or index} cardinality must be one of {sorted(ISSUE_TRACKER_OPS_LABEL_AXIS_CARDINALITIES)!r}",
                )
            )
        labels = axis.get("labels")
        if not isinstance(labels, list) or not labels or not all(isinstance(label, str) and label for label in labels):
            diagnostics.append(
                Diagnostic("semantic conflict", "issue_tracker_ops.label_axes", f"axis {name or index} labels must be a non-empty list of strings")
            )
        elif len(set(labels)) != len(labels):
            diagnostics.append(
                Diagnostic("semantic conflict", "issue_tracker_ops.label_axes", f"axis {name or index} labels must be unique")
            )
        else:
            for label in labels:
                existing_axis = seen_labels.get(label)
                if existing_axis is not None and existing_axis != name:
                    diagnostics.append(
                        Diagnostic(
                            "semantic conflict",
                            "issue_tracker_ops.label_axes",
                            f"label {label!r} appears in both {existing_axis} and {name or index} axes",
                        )
                    )
                else:
                    seen_labels[label] = str(name or index)
    return diagnostics


def issue_tracker_ops_fragment() -> SchemaFragment:
    def execute_requires_disclosure(values: dict[str, Any], requested_behavior: str) -> list[Diagnostic]:
        if requested_behavior == "mutation" and values.get("mode") == "execute" and values.get("external_disclosure") != "allowed":
            return [Diagnostic("semantic conflict", "issue_tracker_ops.external_disclosure", "execute requires external disclosure policy")]
        return []

    return SchemaFragment(
        namespace="issue_tracker_ops",
        version=3,
        fields={
            "mode": FieldSpec(type="string", required=True, enum=["dry-run", "execute"]),
            "external_disclosure": FieldSpec(type="string", required=True, enum=["blocked", "allowed"]),
            "github_token": FieldSpec(type="object", required=False, secret_reference=True),
            "policy_profile_status": FieldSpec(
                type="string",
                required=False,
                enum=["authoritative", "partial", "compatibility", "transitional"],
            ),
            "tracker": FieldSpec(type="object", required=False),
            "adapter_operations": FieldSpec(type="array", required=False),
            "label_axes": FieldSpec(type="array", required=False),
            "role_mappings": FieldSpec(type="object", required=False),
            "dependency_policy": FieldSpec(type="object", required=False),
            "triage_records": FieldSpec(type="object", required=False),
            "fallback_capture": FieldSpec(type="object", required=False),
            "audit": FieldSpec(type="object", required=False),
            "reflection_findings": FieldSpec(type="object", required=False),
            "legacy_policy_surfaces": FieldSpec(type="array", required=False),
            "semantic_policy": FieldSpec(type="object", required=False),
        },
        semantic_validators=(execute_requires_disclosure, issue_tracker_ops_label_axis_diagnostics),
        migrations=(
            MigrationPreview(
                from_version=1,
                field_renames={"operation_mode": "mode"},
                note="rename operation_mode to mode and update Issue Ops policy profile version",
            ),
            MigrationPreview(
                from_version=2,
                field_renames={},
                note="update Issue Ops policy profile version",
            ),
        ),
    )


def diagnostic_matches_namespace(diagnostic_item: dict[str, Any], namespace: str) -> bool:
    path = diagnostic_item.get("path")
    return path == namespace or (isinstance(path, str) and path.startswith(f"{namespace}."))


def diagnostic_evidence_value(diagnostic_item: dict[str, Any], key: str) -> Any:
    evidence = diagnostic_item.get("evidence", {})
    if not isinstance(evidence, dict):
        return None
    return evidence.get(key)


def sorted_present(values: Iterable[Any]) -> list[str]:
    return sorted_unique(value for value in values if isinstance(value, str) and value)


def authority_readiness_from_effective(effective: dict[str, Any]) -> dict[str, Any]:
    diagnostics = list_or_empty(effective.get("diagnostics", []))
    missing_authorities = sorted_present(
        diagnostic_evidence_value(item, "authority")
        for item in diagnostics
        if isinstance(item, dict) and item.get("kind") == "missing authority"
    )
    untrusted_authorities = sorted_present(
        diagnostic_evidence_value(item, "authority")
        for item in diagnostics
        if (
            isinstance(item, dict)
            and item.get("kind") == "untrusted source"
            and isinstance(item.get("path"), str)
            and item["path"].startswith("agent_equipment_config.authority.")
        )
    )
    return {
        "status": "ready" if not missing_authorities and not untrusted_authorities else "not_ready",
        "missing_authorities": missing_authorities,
        "untrusted_authorities": untrusted_authorities,
    }


def fragment_readiness_from_effective(effective: dict[str, Any], fragments: list[SchemaFragment]) -> dict[str, Any]:
    diagnostics = list_or_empty(effective.get("diagnostics", []))
    effective_values = effective.get("effective", {})
    if not isinstance(effective_values, dict):
        effective_values = {}
    partial = partial_config_from_effective(effective_values, fragments, diagnostics)
    readiness_items: list[dict[str, Any]] = []
    blocking_fragment_kinds = {
        "schema conflict",
        "same-precedence collision",
        "stale schema",
        "semantic conflict",
        "untrusted source",
        "blocked override",
        "missing authority",
        "secret boundary violation",
    }
    for fragment in fragments:
        namespace_diagnostics = [
            item
            for item in diagnostics
            if isinstance(item, dict) and diagnostic_matches_namespace(item, fragment.namespace)
        ]
        diagnostic_kinds = sorted_present(item.get("kind") for item in namespace_diagnostics)
        blocking_diagnostics = [
            item
            for item in namespace_diagnostics
            if item.get("kind") in blocking_fragment_kinds
        ]
        section = partial["sections"][fragment.namespace]
        readiness_items.append(
            {
                "namespace": fragment.namespace,
                "version": fragment.version,
                "status": "ready" if section["status"] == "complete" and not blocking_diagnostics else "not_ready",
                "missing_required": section["missing_required"],
                "diagnostic_kinds": diagnostic_kinds,
                "stale_sources": sorted_present(
                    item.get("source")
                    for item in namespace_diagnostics
                    if item.get("kind") == "stale schema"
                ),
            }
        )
    return {
        "status": "ready" if all(item["status"] == "ready" for item in readiness_items) else "not_ready",
        "fragments": readiness_items,
    }


def config_validation_report(
    layer_paths: list[Path],
    fragments: list[SchemaFragment],
    *,
    requested_behavior: str,
    plain_handoff_paths: list[Path] | None = None,
    include_effective_config: bool = False,
) -> dict[str, Any]:
    effective = effective_config(
        layer_paths,
        fragments,
        requested_behavior=requested_behavior,
        plain_handoff_paths=plain_handoff_paths,
    )
    report = {
        "operation": "config validate",
        "passed": effective["safety_status"] == "usable",
        "safety_status": effective["safety_status"],
        "authority_readiness": authority_readiness_from_effective(effective),
        "fragment_readiness": fragment_readiness_from_effective(effective, fragments),
        "diagnostics": effective["diagnostics"],
        "enforcement_projection": effective["enforcement_projection"],
    }
    if include_effective_config:
        report["effective_config"] = effective
    return report


AUTHORING_PLAN_SCHEMA = "agentworks.config.authoring-plan.v1"
AUTHORING_AUTHORITY = "config_authoring_plan"
AUTHORING_TARGET_CATEGORIES = ["committed durable config", "local-only operator config"]
AUTHORING_REFUSAL_CODE_ORDER = [
    "unsupported_plan_kind",
    "source_category_ineligible",
    "source_untrusted",
    "missing_authority",
    "safety_status_blocking",
    "validation_failed",
    "secret_boundary_violation",
    "ownership_boundary_violation",
    "source_changed",
    "partial_write_blocked",
    "non_deterministic_plan",
]


def parse_authoring_change(item: str) -> dict[str, Any]:
    if "=" not in item:
        raise ConfigError(f"authoring change {item!r} must use namespace.field=value")
    path, raw_value = item.split("=", 1)
    path = path.strip()
    if "." not in path or not all(part.strip() for part in path.split(".")):
        raise ConfigError(f"authoring change path {path!r} must use namespace.field")
    try:
        value: JSONValue = json.loads(raw_value)
    except JSONDecodeError:
        value = raw_value
    return {"path": path, "value": value}


def parse_authoring_changes(items: list[str]) -> list[dict[str, Any]]:
    if not items:
        raise ConfigError("authoring operations require at least one --set change")
    changes = sorted((parse_authoring_change(item) for item in items), key=lambda item: item["path"])
    return changes


def authoring_duplicate_paths(changes: list[dict[str, Any]]) -> list[str]:
    seen: set[str] = set()
    duplicates: list[str] = []
    for change in changes:
        path = change["path"]
        if path in seen:
            duplicates.append(path)
        seen.add(path)
    return sorted(set(duplicates))


def lookup_field_spec(path: str, fragments: list[SchemaFragment] | None) -> FieldSpec | None:
    if not fragments or "." not in path:
        return None
    parts = path.split(".")
    namespace, field_name = parts[0], parts[1]
    for fragment in fragments:
        if fragment.namespace == namespace:
            return fragment.fields.get(field_name)
    return None


def authoring_secret_reference_violation(
    path: str,
    value: JSONValue,
    *,
    field_spec: FieldSpec | None = None,
    declared_secret_reference: bool = False,
) -> bool:
    if value is None:
        return False
    parts = path.split(".")
    sensitive_parts = [part for part in parts[1:] if sensitive_key(part)]
    declared_secret_ref = declared_secret_reference or (field_spec is not None and field_spec.secret_reference)
    if not sensitive_parts and not declared_secret_ref:
        return direct_sensitive_value(value, path)
    if len(parts) > 2:
        return True
    if not isinstance(value, dict):
        return True
    if secret_reference_candidate(value) and value.get("name") == REDACTED:
        return True
    if secret_reference(value) is None:
        return True
    metadata_keys = {normalized_key(key) for key in value}
    if not metadata_keys <= SECRET_REFERENCE_METADATA_KEYS:
        return True
    if not isinstance(value.get("scope", ""), str):
        return True
    required_for = value.get("required_for", "mutation")
    if not isinstance(required_for, str) or required_for not in REQUIRED_FOR_VALUES:
        return True
    return bool(direct_value_keys_in_secret_reference(value))


def ordered_refusal_codes(codes: Iterable[str]) -> list[str]:
    code_set = set(codes)
    known = [code for code in AUTHORING_REFUSAL_CODE_ORDER if code in code_set]
    unknown = sorted(code for code in code_set if code not in AUTHORING_REFUSAL_CODE_ORDER)
    return [*known, *unknown]


def authoring_affected_fields(changes: list[dict[str, Any]]) -> list[str]:
    return [change["path"] for change in changes]


def authoring_affected_namespaces(changes: list[dict[str, Any]]) -> list[str]:
    return sorted({change["path"].split(".", 1)[0] for change in changes})


def authoring_change_refusal_codes(
    changes: list[dict[str, Any]],
    fragments: list[SchemaFragment] | None = None,
) -> list[str]:
    codes: list[str] = []
    if authoring_duplicate_paths(changes):
        codes.append("non_deterministic_plan")
    if any(
        authoring_secret_reference_violation(
            change["path"],
            change["value"],
            field_spec=lookup_field_spec(change["path"], fragments),
        )
        for change in changes
    ):
        codes.append("secret_boundary_violation")
    return ordered_refusal_codes(codes)


def public_authoring_change(
    change: dict[str, Any],
    fragments: list[SchemaFragment] | None = None,
) -> dict[str, Any]:
    path = change["path"]
    return {"path": path, "value": public_authoring_value(path, change["value"], fragments=fragments)}


def public_authoring_changes(
    changes: list[dict[str, Any]],
    fragments: list[SchemaFragment] | None = None,
) -> list[dict[str, Any]]:
    return [public_authoring_change(change, fragments=fragments) for change in changes]


def config_proposal(
    changes: list[dict[str, Any]],
    fragments: list[SchemaFragment],
    *,
    rationale: str | None = None,
) -> dict[str, Any]:
    fragments = validate_registered_fragments(fragments)
    affected_fields = authoring_affected_fields(changes)
    affected_namespaces = authoring_affected_namespaces(changes)
    public_changes = public_authoring_changes(changes, fragments=fragments)
    path_errors = authoring_change_path_errors(changes, fragments)
    value_errors = authoring_change_value_errors(changes, fragments)
    refusal_codes = authoring_change_refusal_codes(changes, fragments=fragments)
    if path_errors or value_errors:
        refusal_codes.append("validation_failed")
    refusal_codes = ordered_refusal_codes(refusal_codes)
    candidate = {
        "rationale": rationale or "requested Config authoring change",
        "changes": public_changes,
        "affected_namespaces": affected_namespaces,
        "affected_fields": affected_fields,
        "possible_target_categories": AUTHORING_TARGET_CATEGORIES,
        "source_target": None,
        "path_errors": path_errors,
        "value_errors": value_errors,
        "refusal_codes": refusal_codes,
    }
    return {
        "operation": "config propose",
        "plan_surface": "proposal",
        "source_target": None,
        "affected_namespaces": affected_namespaces,
        "affected_fields": affected_fields,
        "possible_target_categories": AUTHORING_TARGET_CATEGORIES,
        "candidates": [candidate],
        "path_errors": path_errors,
        "value_errors": value_errors,
        "refusal_codes": refusal_codes,
    }


def source_fingerprint(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


def authoring_source_durability(category: str | None) -> tuple[str, bool]:
    if category == "committed durable config":
        return ("durable project evidence", True)
    if category == "local-only operator config":
        return ("local-only operator evidence", False)
    return ("instance-scoped scratch", False)


def authoring_source_identity(layer: Layer | None) -> dict[str, Any] | None:
    if layer is None:
        return None
    return {
        "name": layer.name,
        "category": layer.category,
        "path": layer.path,
        "trusted": layer.trusted,
        "precedence": layer.precedence,
        "source_order": layer.source_order,
    }


def find_layer_by_path(layers: list[Layer], source_target: Path | str) -> Layer | None:
    target_path = Path(source_target) if not isinstance(source_target, Path) else source_target
    for layer in layers:
        if Path(layer.path) == target_path:
            return layer
    try:
        requested = target_path.resolve()
    except (OSError, ValueError):
        try:
            requested = target_path.absolute()
        except (OSError, ValueError):
            return None
    for layer in layers:
        path = Path(layer.path)
        try:
            if path.resolve() == requested:
                return layer
        except (OSError, ValueError):
            try:
                if path.absolute() == requested:
                    return layer
            except (OSError, ValueError):
                continue
    return None


AUTHORING_COMMITTED_POLICY_LAYER_NAMES = frozenset(
    {
        "organization or tracker policy",
        "repository policy",
        "project or issue-set policy",
    }
)


def authoring_authority_evidence(
    layers: list[Layer],
    *,
    plan_authority: str | None,
    target_layer: Layer | None,
    allow_configured: bool = True,
) -> dict[str, Any]:
    if plan_authority == "operator":
        return {
            "status": "accepted",
            "source": "operator",
            "authority": "operator",
        }
    if allow_configured and target_layer is not None and target_layer.category in AUTHORING_TARGET_CATEGORIES:
        for layer in layers:
            if not layer.trusted:
                continue
            if layer.category == "committed durable config":
                if layer.name not in AUTHORING_COMMITTED_POLICY_LAYER_NAMES:
                    continue
            elif (
                layer.category == "local-only operator config"
                and target_layer.category == "local-only operator config"
            ):
                if layer.name != "user/operator local overrides":
                    continue
            else:
                continue
            if layer.precedence > target_layer.precedence:
                continue
            if layer.precedence == target_layer.precedence and layer.source_order > target_layer.source_order:
                continue
            authority_table = layer.metadata.get("authority", {})
            if isinstance(authority_table, dict) and authority_table.get(AUTHORING_AUTHORITY) == "usable":
                return {
                    "status": "accepted",
                    "source": f"configured:{layer.name}:{layer.path}",
                    "authority": AUTHORING_AUTHORITY,
                }
    return {
        "status": "missing",
        "source": "not supplied",
        "authority": AUTHORING_AUTHORITY,
    }


def authoring_path_parts(change: dict[str, Any]) -> list[str]:
    return change["path"].split(".")


def authoring_change_path_errors(changes: list[dict[str, Any]], fragments: list[SchemaFragment]) -> list[dict[str, Any]]:
    fragments_by_namespace = {fragment.namespace: fragment for fragment in fragments}
    errors: list[dict[str, Any]] = []
    for change in changes:
        parts = authoring_path_parts(change)
        namespace = parts[0]
        field_name = parts[1] if len(parts) > 1 else ""
        fragment = fragments_by_namespace.get(namespace)
        if fragment is None:
            errors.append({"path": change["path"], "detail": "unknown schema namespace"})
            continue
        field = fragment.fields.get(field_name)
        if field is None:
            errors.append({"path": change["path"], "detail": "unknown schema field"})
            continue
        if len(parts) > 2 and field.type != "object":
            errors.append({"path": change["path"], "detail": "nested authoring path requires an object field"})
    return errors


def authoring_change_value_errors(changes: list[dict[str, Any]], fragments: list[SchemaFragment]) -> list[dict[str, Any]]:
    fragments_by_namespace = {fragment.namespace: fragment for fragment in fragments}
    errors: list[dict[str, Any]] = []
    for change in changes:
        parts = authoring_path_parts(change)
        namespace = parts[0]
        field_name = parts[1] if len(parts) > 1 else ""
        fragment = fragments_by_namespace.get(namespace)
        if fragment is None:
            continue
        field = fragment.fields.get(field_name)
        if field is None:
            continue
        if len(parts) > 2:
            continue
        value = change["value"]
        if value is None:
            detail = "missing required value" if len(parts) == 2 and field.required else "null authoring values are not representable in TOML"
            errors.append({"path": change["path"], "detail": detail})
            continue
        for item in validate_field(value, field, change["path"], None):
            errors.append({"path": change["path"], "detail": item.detail})
    return errors


def nested_get(data: dict[str, Any], parts: list[str]) -> JSONValue | object:
    current: Any = data
    for part in parts:
        if not isinstance(current, dict) or part not in current:
            return MISSING
        current = current[part]
    return current


def nested_set(data: dict[str, Any], parts: list[str], value: JSONValue) -> None:
    current: dict[str, Any] = data
    for part in parts[:-1]:
        item = current.get(part)
        if not isinstance(item, dict):
            item = {}
            current[part] = item
        current = item
    current[parts[-1]] = value


def public_authoring_value(
    path: str,
    value: JSONValue | object,
    *,
    fragments: list[SchemaFragment] | None = None,
) -> JSONValue | dict[str, Any]:
    if value is MISSING:
        return dict(ABSENT)
    if authoring_secret_reference_violation(path, value, field_spec=lookup_field_spec(path, fragments)):
        return REDACTED
    return redacted_if_direct_secret(value, path)


def projected_layer(layer: Layer, changes: list[dict[str, Any]]) -> Layer:
    data = copy.deepcopy(layer.data)
    for change in changes:
        nested_set(data, authoring_path_parts(change), change["value"])
    return Layer(
        name=layer.name,
        category=layer.category,
        path=layer.path,
        precedence=layer.precedence,
        source_order=layer.source_order,
        data=data,
        metadata=copy.deepcopy(layer.metadata),
        trusted=layer.trusted,
    )


def authoring_change_diff(
    layer: Layer,
    changes: list[dict[str, Any]],
    *,
    fragments: list[SchemaFragment] | None = None,
) -> list[dict[str, Any]]:
    diff: list[dict[str, Any]] = []
    for change in changes:
        path = change["path"]
        diff.append(
            {
                "path": path,
                "before": public_authoring_value(path, nested_get(layer.data, authoring_path_parts(change)), fragments=fragments),
                "after": public_authoring_value(path, change["value"], fragments=fragments),
            }
        )
    return diff


def authoring_effective_refusal_codes(effective: dict[str, Any]) -> list[str]:
    diagnostic_kinds = {
        item.get("kind")
        for item in list_or_empty(effective.get("diagnostics", []))
        if isinstance(item, dict)
    }
    codes: list[str] = []
    if "missing authority" in diagnostic_kinds:
        codes.append("missing_authority")
    if effective.get("safety_status") != "usable":
        codes.append("safety_status_blocking")
    if diagnostic_kinds & {"schema conflict", "semantic conflict", "blocked override", "same-precedence collision"}:
        codes.append("validation_failed")
    if "secret boundary violation" in diagnostic_kinds:
        codes.append("secret_boundary_violation")
    return ordered_refusal_codes(codes)


def layer_validation_diagnostics(
    layer: Layer,
    fragments: list[SchemaFragment],
    *,
    requested_behavior: str,
) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    for fragment in fragments:
        section = namespace_section(layer, fragment.namespace)
        plain_values: dict[str, Any] = {}
        present_secret_refs: set[str] = set()
        for field_name, field_spec in fragment.fields.items():
            path = f"{fragment.namespace}.{field_name}"
            if field_name not in section:
                if field_spec.required:
                    diagnostics.append(diagnostic("schema conflict", path, "missing required value", layer))
                    plain_values[field_name] = None
                elif field_spec.default is not None:
                    default_secret = evaluate_field_secret_boundary(path, field_spec.default, field_spec)
                    if default_secret.direct_secret_value:
                        diagnostics.append(
                            secret_boundary_violation_diagnostic(
                                path,
                                layer,
                                keys=default_secret.direct_secret_keys,
                            )
                        )
                    if default_secret.valid_secret_reference:
                        present_secret_refs.add(field_name)
                    plain_values[field_name] = (
                        None
                        if (default_secret.reference is not None or default_secret.direct_secret_value)
                        else field_spec.default
                    )
                else:
                    plain_values[field_name] = None
                continue
            value = section[field_name]
            if value is None and field_spec.required:
                diagnostics.append(diagnostic("schema conflict", path, "missing required value", layer))
                plain_values[field_name] = None
                continue
            diagnostics.extend(validate_field(value, field_spec, path, layer))
            secret_eval = evaluate_field_secret_boundary(path, value, field_spec)
            if secret_eval.direct_secret_value:
                diagnostics.append(
                    secret_boundary_violation_diagnostic(path, layer, keys=secret_eval.direct_secret_keys)
                )
            if secret_eval.valid_secret_reference:
                present_secret_refs.add(field_name)
            plain_values[field_name] = (
                None if (secret_eval.reference is not None or secret_eval.direct_secret_value) else value
            )
        for field_name, value in section.items():
            if field_name not in fragment.fields:
                diagnostics.append(diagnostic("schema conflict", f"{fragment.namespace}.{field_name}", "unknown schema field", layer))
                plain_values[field_name] = value
        for validator in fragment.semantic_validators:
            diagnostics.extend(validator(plain_values, requested_behavior))
        if fragment.semantic_rules:
            diagnostics.extend(
                evaluate_declarative_semantic_rules(
                    fragment,
                    plain_values,
                    requested_behavior,
                    present_secret_refs=present_secret_refs,
                )
            )
    return dedupe_diagnostics(diagnostics)


def authoring_layer_refusal_codes(diagnostics: list[Diagnostic]) -> list[str]:
    kinds = {item.kind for item in diagnostics}
    codes: list[str] = []
    if kinds & {"schema conflict", "semantic conflict"}:
        codes.append("validation_failed")
    if "secret boundary violation" in kinds:
        codes.append("secret_boundary_violation")
    return ordered_refusal_codes(codes)


def validation_result_from_effective(
    effective: dict[str, Any],
    *,
    projection_status: str,
    path_errors: list[dict[str, Any]],
    value_errors: list[dict[str, Any]] | None = None,
    blocking_change_codes: Iterable[str],
    planned_source_diagnostics: list[Diagnostic] | None = None,
) -> dict[str, Any]:
    value_errors = value_errors or []
    planned_source_diagnostics = planned_source_diagnostics or []
    diagnostic_kinds = sorted_present(
        item.get("kind")
        for item in list_or_empty(effective.get("diagnostics", []))
        if isinstance(item, dict)
    )
    planned_source_diagnostic_kinds = sorted_present(item.kind for item in planned_source_diagnostics)
    blocking_codes = list(blocking_change_codes)
    blocking_planned_source_diagnostics = [
        item for item in planned_source_diagnostics if item.kind != "deprecated field"
    ]
    passed = (
        projection_status == "projected"
        and not path_errors
        and not value_errors
        and not blocking_codes
        and not blocking_planned_source_diagnostics
        and effective.get("safety_status") == "usable"
    )
    return {
        "passed": passed,
        "projection_status": projection_status,
        "safety_status": effective.get("safety_status"),
        "diagnostic_kinds": diagnostic_kinds,
        "planned_source_diagnostic_kinds": planned_source_diagnostic_kinds,
        "planned_source_diagnostics": [asdict(item) for item in planned_source_diagnostics],
        "path_errors": path_errors,
        "value_errors": value_errors,
        "blocking_change_codes": blocking_codes,
    }


def virtual_effective_with_status(effective: dict[str, Any], projection_status: str) -> dict[str, Any]:
    virtual = copy.deepcopy(effective)
    virtual["projection_status"] = projection_status
    return virtual


def authoring_audit_preview(
    *,
    plan_kind: str,
    source_target: str,
    source_category: str | None,
    refusal_codes: list[str],
) -> dict[str, Any]:
    source_durability, project_truth = authoring_source_durability(source_category)
    return {
        "action": "config authoring plan preview",
        "plan_kind": plan_kind,
        "source": source_target,
        "source_category": source_category,
        "would_write": False,
        "result": "refused" if refusal_codes else "planned",
        "refusal_codes": refusal_codes,
        "artifact_durability": "review-only output",
        "source_artifact_durability": source_durability,
        "project_truth_after_apply": project_truth,
        "rollback": "no source write has occurred; apply rechecks the reviewed plan before mutation",
    }


def authoring_plan_artifact(
    *,
    operation: str,
    plan_kind: str,
    source_target: Path | str,
    source_category: str | None,
    source_identity: dict[str, Any] | None,
    precondition_fingerprint: str | None,
    change_payload: dict[str, Any],
    authority_evidence: dict[str, Any],
    validation_result: dict[str, Any],
    virtual_effective: dict[str, Any],
    refusal_codes: list[str],
    rationale: str | None,
) -> dict[str, Any]:
    source_target_text = source_target.as_posix() if isinstance(source_target, Path) else source_target
    return {
        "schema": AUTHORING_PLAN_SCHEMA,
        "operation": operation,
        "plan_surface": "reviewed-plan",
        "plan_kind": plan_kind,
        "source_target": source_target_text,
        "source_category": source_category,
        "source_identity": source_identity,
        "precondition_fingerprint": precondition_fingerprint,
        "change_payload": change_payload,
        "authority_evidence": authority_evidence,
        "validation_result": validation_result,
        "virtual_post_change_effective_config": virtual_effective,
        "audit_preview": authoring_audit_preview(
            plan_kind=plan_kind,
            source_target=source_target_text,
            source_category=source_category,
            refusal_codes=refusal_codes,
        ),
        "refusal_codes": refusal_codes,
        "durability_classification": "review-only output",
        "rationale": rationale or "requested Config authoring change",
    }


def config_patch_plan(
    layer_paths: list[Path],
    fragments: list[SchemaFragment],
    *,
    source_target: Path | str,
    changes: list[dict[str, Any]],
    plan_authority: str | None = None,
    requested_behavior: str = "mutation",
    rationale: str | None = None,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    expected_root_identity: tuple[int, int] | None = None,
) -> dict[str, Any]:
    fragments = validate_registered_fragments(fragments)
    if expected_root_identity is not None:
        _raw_root_abs, canonical_root = resolve_allowed_write_root(allowed_root)
        with open_pinned_write_root(
            canonical_root,
            expected_root_identity=expected_root_identity,
        ):
            pass
    source_snapshots: dict[Path, str] = {}
    layers = load_layers(layer_paths, source_snapshots=source_snapshots)
    validated_target, _resolved_root, target_error = validate_write_target(
        source_target,
        allowed_root=allowed_root,
        forbidden_write_roots=forbidden_write_roots,
        expected_root_identity=expected_root_identity,
    )
    target_layer = None if target_error is not None or validated_target is None else find_layer_by_path(layers, validated_target)
    current_effective = effective_config_from_layers(layers, fragments, requested_behavior=requested_behavior)
    change_codes = authoring_change_refusal_codes(changes, fragments=fragments)
    path_errors = authoring_change_path_errors(changes, fragments)
    value_errors = authoring_change_value_errors(changes, fragments)
    refusal_codes: list[str] = [*change_codes]
    if target_error is not None:
        refusal_codes.append("ownership_boundary_violation")
        path_errors = [*path_errors, {"path": "source_target", "detail": target_error}]
    if target_layer is None:
        refusal_codes.append("source_changed")
        authority_evidence = authoring_authority_evidence(layers, plan_authority=plan_authority, target_layer=None)
        if authority_evidence["status"] != "accepted":
            refusal_codes.append("missing_authority")
        if path_errors or value_errors:
            refusal_codes.append("validation_failed")
        validation_result = validation_result_from_effective(
            current_effective,
            projection_status="blocked",
            path_errors=path_errors,
            value_errors=value_errors,
            blocking_change_codes=[*change_codes, *(["ownership_boundary_violation"] if target_error is not None else [])],
        )
        refusal_codes = ordered_refusal_codes(refusal_codes)
        return authoring_plan_artifact(
            operation="config patch",
            plan_kind="patch-layer",
            source_target=source_target,
            source_category=None,
            source_identity=None,
            precondition_fingerprint=None,
            change_payload={"type": "diff", "changes": public_authoring_changes(changes, fragments=fragments)},
            authority_evidence=authority_evidence,
            validation_result=validation_result,
            virtual_effective=virtual_effective_with_status(current_effective, "blocked"),
            refusal_codes=refusal_codes,
            rationale=rationale,
        )
    if target_layer.category not in AUTHORING_TARGET_CATEGORIES:
        refusal_codes.append("source_category_ineligible")
    if not target_layer.trusted:
        refusal_codes.append("source_untrusted")
    authority_evidence = authoring_authority_evidence(layers, plan_authority=plan_authority, target_layer=target_layer)
    if authority_evidence["status"] != "accepted":
        refusal_codes.append("missing_authority")
    if path_errors or value_errors:
        refusal_codes.append("validation_failed")
    can_project = not any(
        code in refusal_codes
        for code in ("non_deterministic_plan", "secret_boundary_violation", "ownership_boundary_violation")
    )
    planned_source_diagnostics: list[Diagnostic] = []
    if can_project:
        projected_target_layer = projected_layer(target_layer, changes)
        planned_source_diagnostics = layer_validation_diagnostics(
            projected_target_layer,
            fragments,
            requested_behavior=requested_behavior,
        )
        projected_layers = [projected_target_layer if layer is target_layer else layer for layer in layers]
        virtual_effective = effective_config_from_layers(projected_layers, fragments, requested_behavior=requested_behavior)
        projection_status = "projected"
    else:
        virtual_effective = current_effective
        projection_status = "blocked"
    validation_result = validation_result_from_effective(
        virtual_effective,
        projection_status=projection_status,
        path_errors=path_errors,
        value_errors=value_errors,
        blocking_change_codes=[*change_codes, *(["ownership_boundary_violation"] if target_error is not None else [])],
        planned_source_diagnostics=planned_source_diagnostics,
    )
    if projection_status == "projected":
        refusal_codes.extend(authoring_effective_refusal_codes(virtual_effective))
        refusal_codes.extend(authoring_layer_refusal_codes(planned_source_diagnostics))
    refusal_codes = ordered_refusal_codes(refusal_codes)
    snapshot = source_snapshots.get(Path(target_layer.path).resolve())
    return authoring_plan_artifact(
        operation="config patch",
        plan_kind="patch-layer",
        source_target=source_target,
        source_category=target_layer.category,
        source_identity=authoring_source_identity(target_layer),
        precondition_fingerprint=source_fingerprint(snapshot) if snapshot is not None else None,
        change_payload={"type": "diff", "changes": authoring_change_diff(target_layer, changes, fragments=fragments)},
        authority_evidence=authority_evidence,
        validation_result=validation_result,
        virtual_effective=virtual_effective_with_status(virtual_effective, projection_status),
        refusal_codes=refusal_codes,
        rationale=rationale,
    )


def create_layer_payload(
    layer_name: str,
    source_category: str,
    fragments: list[SchemaFragment],
    changes: list[dict[str, Any]],
    *,
    redact: bool = False,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "layer": {
            "name": layer_name,
            "category": source_category,
            "trusted": True,
        },
        "fragment_versions": {fragment.namespace: fragment.version for fragment in fragments},
    }
    data: dict[str, Any] = {}
    for change in changes:
        value = public_authoring_value(change["path"], change["value"], fragments=fragments) if redact else change["value"]
        nested_set(data, authoring_path_parts(change), value)
    return {
        "agent_equipment_config": metadata,
        **data,
    }


def layer_from_create_payload(destination: Path | str, payload: dict[str, Any], source_order: int) -> Layer:
    root_metadata = payload["agent_equipment_config"]
    layer_metadata = root_metadata["layer"]
    data = {key: value for key, value in payload.items() if key != "agent_equipment_config"}
    return Layer(
        name=layer_metadata["name"],
        category=layer_metadata["category"],
        path=destination.as_posix() if isinstance(destination, Path) else destination,
        precedence=LAYER_PRECEDENCE.index(layer_metadata["name"]),
        source_order=source_order,
        data=data,
        metadata=root_metadata,
        trusted=True,
    )


def create_layer_plan(
    layer_paths: list[Path],
    fragments: list[SchemaFragment],
    *,
    destination: Path | str,
    layer_name: str,
    source_category: str,
    changes: list[dict[str, Any]],
    plan_authority: str | None = None,
    requested_behavior: str = "mutation",
    rationale: str | None = None,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    expected_root_identity: tuple[int, int] | None = None,
) -> dict[str, Any]:
    fragments = validate_registered_fragments(fragments)
    with contextlib.ExitStack() as stack:
        root_fd: int | None = None
        try:
            raw_root_abs, canonical_root = resolve_allowed_write_root(allowed_root)
            root_fd = stack.enter_context(
                open_pinned_write_root(
                    canonical_root,
                    expected_root_identity=expected_root_identity,
                )
            )
        except ConfigError as exc:
            if expected_root_identity is not None:
                raise
            validated_target, resolved_root, target_error = None, None, str(exc)
        else:
            validated_target, resolved_root, target_error = validate_write_target_under_root_fd(
                destination,
                raw_root_abs=raw_root_abs,
                resolved_root=canonical_root,
                root_fd=root_fd,
                forbidden_write_roots=forbidden_write_roots,
            )
        layers = load_layers(layer_paths)
        target_exists = False
        if target_error is None and validated_target is not None and resolved_root is not None and root_fd is not None:
            try:
                target_exists = lstat_target_under_root_fd(validated_target, resolved_root, root_fd) is not None
            except ConfigError as exc:
                target_error = str(exc)
            except OSError:
                target_exists = True
        change_codes = authoring_change_refusal_codes(changes, fragments=fragments)
        path_errors = authoring_change_path_errors(changes, fragments)
        value_errors = authoring_change_value_errors(changes, fragments)
        refusal_codes: list[str] = [*change_codes]
        if target_error is not None:
            refusal_codes.append("ownership_boundary_violation")
            path_errors = [*path_errors, {"path": "destination", "detail": target_error}]
        elif target_exists:
            refusal_codes.append("source_changed")
        if source_category not in AUTHORING_TARGET_CATEGORIES:
            refusal_codes.append("source_category_ineligible")
        if path_errors or value_errors:
            refusal_codes.append("validation_failed")
        create_payload = create_layer_payload(layer_name, source_category, fragments, changes)
        public_create_payload = create_layer_payload(layer_name, source_category, fragments, changes, redact=True)
        planned_layer = layer_from_create_payload(destination, create_payload, len(layers))
        planned_source_diagnostics = layer_validation_diagnostics(
            planned_layer,
            fragments,
            requested_behavior=requested_behavior,
        )
        authority_evidence = authoring_authority_evidence(layers, plan_authority=plan_authority, target_layer=planned_layer)
        if authority_evidence["status"] != "accepted":
            refusal_codes.append("missing_authority")
        source_blocking_codes = {
            "source_changed",
            "source_category_ineligible",
            "non_deterministic_plan",
            "secret_boundary_violation",
            "ownership_boundary_violation",
        }
        if not any(code in refusal_codes for code in source_blocking_codes):
            virtual_effective = effective_config_from_layers([*layers, planned_layer], fragments, requested_behavior=requested_behavior)
            projection_status = "projected"
        else:
            virtual_effective = effective_config_from_layers(layers, fragments, requested_behavior=requested_behavior)
            projection_status = "blocked"
        validation_result = validation_result_from_effective(
            virtual_effective,
            projection_status=projection_status,
            path_errors=path_errors,
            value_errors=value_errors,
            blocking_change_codes=[*change_codes, *(["ownership_boundary_violation"] if target_error is not None else [])],
            planned_source_diagnostics=planned_source_diagnostics,
        )
        if projection_status == "projected":
            refusal_codes.extend(authoring_effective_refusal_codes(virtual_effective))
        refusal_codes.extend(authoring_layer_refusal_codes(planned_source_diagnostics))
        refusal_codes = ordered_refusal_codes(refusal_codes)
        absent_or_fingerprint: str | None = "absent"
        if target_error is not None:
            absent_or_fingerprint = None
        elif validated_target is not None and resolved_root is not None and root_fd is not None and target_exists:
            try:
                absent_or_fingerprint = source_fingerprint(
                    read_regular_text_no_follow(
                        validated_target,
                        validated_root=resolved_root,
                        root_fd=root_fd,
                    )
                )
            except (ConfigError, OSError, UnicodeDecodeError):
                absent_or_fingerprint = "unreadable"
        return authoring_plan_artifact(
            operation="create-layer",
            plan_kind="create-layer",
            source_target=destination,
            source_category=source_category,
            source_identity=authoring_source_identity(planned_layer),
            precondition_fingerprint=absent_or_fingerprint,
            change_payload={
                "type": "create",
                "create_payload": public_create_payload,
                "changes": authoring_change_diff(
                    Layer(
                        name=layer_name,
                        category=source_category,
                        path=destination.as_posix() if isinstance(destination, Path) else destination,
                        precedence=LAYER_PRECEDENCE.index(layer_name),
                        source_order=len(layers),
                        data={},
                        metadata=create_payload["agent_equipment_config"],
                        trusted=True,
                    ),
                    changes,
                    fragments=fragments,
                ),
            },
            authority_evidence=authority_evidence,
            validation_result=validation_result,
            virtual_effective=virtual_effective_with_status(virtual_effective, projection_status),
            refusal_codes=refusal_codes,
            rationale=rationale,
        )


def read_authoring_plan(path: str, *, stdin: TextIO | None = None) -> dict[str, Any]:
    text = (stdin or sys.stdin).read() if path == "-" else Path(path).read_text(encoding="utf-8")
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise ConfigError("config apply plan must be a JSON object")
    return payload


def path_matches(left: Path, right: Path) -> bool:
    if left == right:
        return True
    try:
        return left.resolve() == right.resolve()
    except (OSError, ValueError):
        try:
            return left.absolute() == right.absolute()
        except (OSError, ValueError):
            return False


def append_missing_layer_path(layer_paths: list[Path], target: Path) -> list[Path]:
    if any(path_matches(path, target) for path in layer_paths):
        return layer_paths
    return [*layer_paths, target]


def authoring_plan_schema_errors(plan: dict[str, Any]) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    plan_kind = plan.get("plan_kind")
    if plan.get("schema") != AUTHORING_PLAN_SCHEMA:
        errors.append({"path": "schema", "detail": f"expected {AUTHORING_PLAN_SCHEMA}"})
    if plan.get("plan_surface") != "reviewed-plan":
        errors.append({"path": "plan_surface", "detail": "expected reviewed-plan"})
    if not isinstance(plan.get("source_target"), str) or not plan.get("source_target"):
        errors.append({"path": "source_target", "detail": "required string"})
    if not isinstance(plan.get("source_category"), str):
        errors.append({"path": "source_category", "detail": "required string"})
    if not isinstance(plan.get("precondition_fingerprint"), str):
        errors.append({"path": "precondition_fingerprint", "detail": "required string"})
    change_payload = plan.get("change_payload")
    if not isinstance(change_payload, dict):
        errors.append({"path": "change_payload", "detail": "required object"})
    elif plan_kind == "patch-layer" and change_payload.get("type") != "diff":
        errors.append({"path": "change_payload.type", "detail": "expected diff"})
    elif plan_kind == "create-layer" and change_payload.get("type") != "create":
        errors.append({"path": "change_payload.type", "detail": "expected create"})
    if not isinstance(plan.get("validation_result"), dict):
        errors.append({"path": "validation_result", "detail": "required object"})
    if not isinstance(plan.get("authority_evidence"), dict):
        errors.append({"path": "authority_evidence", "detail": "required object"})
    refusal_codes = plan.get("refusal_codes")
    if not isinstance(refusal_codes, list) or any(not isinstance(code, str) for code in refusal_codes):
        errors.append({"path": "refusal_codes", "detail": "required string array"})
    return errors


def authoring_plan_namespaces(plan: dict[str, Any]) -> list[str]:
    payload = plan.get("change_payload", {})
    namespaces: set[str] = set()
    if isinstance(payload, dict):
        changes = payload.get("changes", [])
        if isinstance(changes, list):
            for change in changes:
                if isinstance(change, dict) and isinstance(change.get("path"), str) and "." in change["path"]:
                    namespaces.add(change["path"].split(".", 1)[0])
        create_payload = payload.get("create_payload", {})
        if isinstance(create_payload, dict):
            namespaces.update(key for key in create_payload if key != "agent_equipment_config")
            if plan.get("plan_kind") == "create-layer":
                metadata = create_payload.get("agent_equipment_config", {})
                versions = metadata.get("fragment_versions", {}) if isinstance(metadata, dict) else {}
                if isinstance(versions, dict):
                    namespaces.update(versions)
    virtual_effective = plan.get("virtual_post_change_effective_config")
    if isinstance(virtual_effective, dict):
        effective_map = virtual_effective.get("effective")
        if isinstance(effective_map, dict):
            namespaces.update(key for key in effective_map if isinstance(key, str) and key)
    return sorted(namespaces)


def authoring_fragments_for_apply(plan: dict[str, Any], fragments: list[SchemaFragment]) -> tuple[list[SchemaFragment], list[dict[str, str]]]:
    validated = validate_registered_fragments(fragments)
    provided = {fragment.namespace: fragment for fragment in validated}
    known_builtin = {name: builder() for name, builder in MCP_FRAGMENT_BUILDERS.items()}
    namespaces = authoring_plan_namespaces(plan)
    selected: list[SchemaFragment] = list(validated)
    selected_namespaces = set(provided)
    errors: list[dict[str, str]] = []
    for namespace in namespaces:
        if namespace in selected_namespaces:
            continue
        if namespace in known_builtin:
            selected.append(known_builtin[namespace])
            selected_namespaces.add(namespace)
        else:
            errors.append({"path": namespace, "detail": "unknown schema namespace"})
    return selected, errors


def authoring_patch_changes_from_plan(plan: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    payload = plan.get("change_payload", {})
    changes_payload = payload.get("changes") if isinstance(payload, dict) else None
    errors: list[dict[str, str]] = []
    changes: list[dict[str, Any]] = []
    if not isinstance(changes_payload, list):
        return [], [{"path": "change_payload.changes", "detail": "required array"}]
    for index, item in enumerate(changes_payload):
        if not isinstance(item, dict):
            errors.append({"path": f"change_payload.changes[{index}]", "detail": "required object"})
            continue
        path = item.get("path")
        if not isinstance(path, str):
            errors.append({"path": f"change_payload.changes[{index}].path", "detail": "required string"})
            continue
        if "after" not in item:
            errors.append({"path": f"change_payload.changes[{index}].after", "detail": "required value"})
            continue
        changes.append({"path": path, "value": item["after"]})
    return changes, errors


def authoring_plan_refusal_codes(plan: dict[str, Any]) -> list[str]:
    refusal_codes = plan.get("refusal_codes", [])
    if not isinstance(refusal_codes, list):
        return ["validation_failed"]
    return [code for code in refusal_codes if isinstance(code, str)]


def authoring_apply_audit_record(
    *,
    plan_kind: str | None,
    source_target: str | None,
    source_category: str | None,
    authority_evidence: dict[str, Any],
    decision: str,
    result: str,
    refusal_codes: list[str],
    action: str = "config authoring apply decision",
    write_performed: bool = False,
) -> dict[str, Any]:
    source_durability, project_truth = authoring_source_durability(source_category)
    rollback = (
        "atomic source write completed; rollback by reverting committed config or restoring the local operator file"
        if write_performed
        else "no source write occurred"
    )
    return {
        "action": action,
        "plan_kind": plan_kind,
        "source": source_target,
        "source_category": source_category,
        "authority_evidence": authority_evidence,
        "decision": decision,
        "result": result,
        "refusal_codes": refusal_codes,
        "artifact_durability": "mutation audit record",
        "source_artifact_durability": source_durability,
        "project_truth_after_apply": project_truth and write_performed,
        "rollback": rollback,
        "write_performed": write_performed,
    }


def authoring_apply_result(
    plan: dict[str, Any],
    *,
    result: str,
    refusal_codes: list[str],
    authority_evidence: dict[str, Any] | None = None,
    validation_result: dict[str, Any] | None = None,
    virtual_effective: dict[str, Any] | None = None,
    current_fingerprint: str | None = None,
    write_failures: list[dict[str, Any]] | None = None,
    audit_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    plan_kind = plan.get("plan_kind") if isinstance(plan.get("plan_kind"), str) else None
    source_target = plan.get("source_target") if isinstance(plan.get("source_target"), str) else None
    source_category = plan.get("source_category") if isinstance(plan.get("source_category"), str) else None
    authority = authority_evidence or (plan.get("authority_evidence") if isinstance(plan.get("authority_evidence"), dict) else {})
    ordered_codes = ordered_refusal_codes(refusal_codes)
    records = audit_records or [
        authoring_apply_audit_record(
            plan_kind=plan_kind,
            source_target=source_target,
            source_category=source_category,
            authority_evidence=authority,
            decision="refused" if ordered_codes else result,
            result=result,
            refusal_codes=ordered_codes,
        )
    ]
    return {
        "operation": "config apply",
        "plan_schema": AUTHORING_PLAN_SCHEMA,
        "plan_kind": plan_kind,
        "source_target": source_target,
        "source_category": source_category,
        "precondition_fingerprint": plan.get("precondition_fingerprint"),
        "current_fingerprint": current_fingerprint,
        "applied": result == "applied",
        "result": result,
        "refusal_codes": ordered_codes,
        "authority_evidence": authority,
        "validation_result": validation_result or plan.get("validation_result"),
        "virtual_post_change_effective_config": virtual_effective or plan.get("virtual_post_change_effective_config"),
        "write_failures": write_failures or [],
        "audit_records": records,
    }


def source_identity_mismatch(
    expected: Any,
    actual: dict[str, Any] | None,
    *,
    path_verified: bool = False,
) -> bool:
    if not isinstance(expected, dict) or actual is None:
        return True
    for key in ("name", "category", "trusted", "precedence", "source_order"):
        if expected.get(key) != actual.get(key):
            return True
    if not isinstance(expected.get("path"), str) or not isinstance(actual.get("path"), str):
        return True
    if path_verified:
        return False
    if not path_matches(Path(expected["path"]), Path(actual["path"])):
        return True
    return False


def source_metadata_mismatch(
    plan: dict[str, Any],
    layer: Layer | None,
    *,
    path_verified: bool = False,
) -> bool:
    if layer is None:
        return True
    return (
        source_identity_mismatch(
            plan.get("source_identity"),
            authoring_source_identity(layer),
            path_verified=path_verified,
        )
        or plan.get("source_category") != layer.category
    )


def apply_refusal_codes_for_validation(
    *,
    plan_codes: list[str],
    schema_errors: list[dict[str, Any]],
    authority_evidence: dict[str, Any],
    validation_result: dict[str, Any],
    virtual_effective: dict[str, Any],
    source_category: str | None,
    source_trusted: bool,
    identity_mismatch: bool,
) -> list[str]:
    codes = [*plan_codes]
    if schema_errors:
        codes.append("validation_failed")
    if source_category not in AUTHORING_TARGET_CATEGORIES:
        codes.append("source_category_ineligible")
    if not source_trusted:
        codes.append("source_untrusted")
    if identity_mismatch:
        codes.append("ownership_boundary_violation")
    if authority_evidence.get("status") != "accepted":
        codes.append("missing_authority")
    if not validation_result.get("passed"):
        codes.append("validation_failed")
    codes.extend(authoring_effective_refusal_codes(virtual_effective))
    if codes:
        codes.append("partial_write_blocked")
    return ordered_refusal_codes(codes)


def config_apply_plan(
    plan: dict[str, Any],
    layer_paths: list[Path],
    fragments: list[SchemaFragment],
    *,
    apply_authority: str | None = None,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    expected_root_identity: tuple[int, int] | None = None,
) -> dict[str, Any]:
    schema_errors = authoring_plan_schema_errors(plan)
    plan_kind = plan.get("plan_kind")
    if plan_kind not in {"patch-layer", "create-layer"}:
        codes = ["unsupported_plan_kind"]
        if schema_errors:
            codes.append("validation_failed")
        return authoring_apply_result(plan, result="refused", refusal_codes=codes)
    fragments, fragment_errors = authoring_fragments_for_apply(plan, fragments)
    schema_errors = [*schema_errors, *fragment_errors]
    if not fragments:
        schema_errors.append({"path": "change_payload", "detail": "no implemented schema fragment selected"})
    raw_source_target = plan.get("source_target")
    plan_codes = authoring_plan_refusal_codes(plan)
    if plan.get("validation_result", {}).get("passed") is not True:
        plan_codes.append("validation_failed")
    if plan.get("authority_evidence", {}).get("status") != "accepted":
        plan_codes.append("missing_authority")

    with contextlib.ExitStack() as stack:
        root_fd: int | None = None
        try:
            raw_root_abs, canonical_root = resolve_allowed_write_root(allowed_root)
            root_fd = stack.enter_context(
                open_pinned_write_root(
                    canonical_root,
                    expected_root_identity=expected_root_identity,
                )
            )
        except ConfigError as exc:
            validated_target, resolved_root, target_error = None, None, str(exc)
        else:
            validated_target, resolved_root, target_error = validate_write_target_under_root_fd(
                raw_source_target if isinstance(raw_source_target, str) else "",
                raw_root_abs=raw_root_abs,
                resolved_root=canonical_root,
                root_fd=root_fd,
                forbidden_write_roots=forbidden_write_roots,
            )
        if target_error is not None or validated_target is None or resolved_root is None or root_fd is None:
            target_field = "source_target" if plan_kind == "patch-layer" else "destination"
            refusal_codes = ordered_refusal_codes(
                [*plan_codes, "ownership_boundary_violation", "validation_failed", "partial_write_blocked"]
            )
            authority_evidence = authoring_authority_evidence(
                [],
                plan_authority=apply_authority,
                target_layer=None,
                allow_configured=False,
            )
            if authority_evidence["status"] != "accepted":
                refusal_codes = ordered_refusal_codes([*refusal_codes, "missing_authority"])
            validation_result = validation_result_from_effective(
                {},
                projection_status="blocked",
                path_errors=[*schema_errors, {"path": target_field, "detail": target_error or "write target is invalid"}],
                blocking_change_codes=[*plan_codes, "ownership_boundary_violation"],
            )
            return authoring_apply_result(
                plan,
                result="refused",
                refusal_codes=refusal_codes,
                authority_evidence=authority_evidence,
                validation_result=validation_result,
                virtual_effective=None,
                current_fingerprint=None,
            )

        classified_layers: list[tuple[Path, Path | None]] = []
        for entry in layer_paths:
            in_root_path, _entry_root, in_root_err = validate_write_target_under_root_fd(
                entry,
                raw_root_abs=raw_root_abs,
                resolved_root=resolved_root,
                root_fd=root_fd,
                forbidden_write_roots=(),
            )
            classified_layers.append(
                (entry, in_root_path if in_root_err is None and in_root_path is not None else None)
            )
        identity_path_verified = False
        raw_identity = plan.get("source_identity")
        if isinstance(raw_identity, dict) and isinstance(raw_identity.get("path"), str):
            id_path, _id_root, id_err = validate_write_target_under_root_fd(
                raw_identity["path"],
                raw_root_abs=raw_root_abs,
                resolved_root=resolved_root,
                root_fd=root_fd,
                forbidden_write_roots=(),
            )
            if id_err is None and id_path == validated_target:
                identity_path_verified = True

        if plan_kind == "patch-layer":
            return config_apply_patch_layer_plan(
                plan,
                layer_paths,
                fragments,
                source_target=validated_target,
                resolved_root=resolved_root,
                root_fd=root_fd,
                classified_layers=classified_layers,
                identity_path_verified=identity_path_verified,
                schema_errors=schema_errors,
                plan_codes=plan_codes,
                apply_authority=apply_authority,
            )
        return config_apply_create_layer_plan(
            plan,
            layer_paths,
            fragments,
            destination=validated_target,
            resolved_root=resolved_root,
            root_fd=root_fd,
            classified_layers=classified_layers,
            identity_path_verified=identity_path_verified,
            schema_errors=schema_errors,
            plan_codes=plan_codes,
            apply_authority=apply_authority,
        )


def config_apply_patch_layer_plan(
    plan: dict[str, Any],
    layer_paths: list[Path],
    fragments: list[SchemaFragment],
    *,
    source_target: Path,
    resolved_root: Path,
    root_fd: int,
    classified_layers: list[tuple[Path, Path | None]],
    identity_path_verified: bool,
    schema_errors: list[dict[str, Any]],
    plan_codes: list[str],
    apply_authority: str | None,
) -> dict[str, Any]:
    _ = layer_paths
    current_text: str | None = None
    current_fingerprint: str | None = None
    try:
        current_text = read_regular_text_no_follow(source_target, validated_root=resolved_root, root_fd=root_fd)
        current_fingerprint = source_fingerprint(current_text)
    except (ConfigError, OSError, UnicodeDecodeError):
        plan_codes.append("source_changed")
    if current_fingerprint != plan.get("precondition_fingerprint"):
        plan_codes.append("source_changed")
    all_layer_paths: list[Path] = []
    text_overrides_by_index: dict[int, str] = {}
    target_slot_present = False
    try:
        for entry, pinned_in_root in classified_layers:
            if pinned_in_root == source_target:
                target_slot_present = True
                if current_text is not None:
                    slot_index = len(all_layer_paths)
                    all_layer_paths.append(source_target)
                    text_overrides_by_index[slot_index] = current_text
            elif pinned_in_root is not None:
                slot_index = len(all_layer_paths)
                all_layer_paths.append(pinned_in_root)
                text_overrides_by_index[slot_index] = read_regular_text_no_follow(
                    pinned_in_root,
                    validated_root=resolved_root,
                    root_fd=root_fd,
                )
            else:
                all_layer_paths.append(entry)
        if not target_slot_present and current_text is not None:
            slot_index = len(all_layer_paths)
            all_layer_paths.append(source_target)
            text_overrides_by_index[slot_index] = current_text
        layers = load_layers(all_layer_paths, text_overrides_by_index=text_overrides_by_index)
        target_layer = (
            next((layer for layer in layers if Path(layer.path) == source_target), None)
            if current_text is not None
            else None
        )
    except (ConfigError, OSError, UnicodeDecodeError):
        layers = []
        target_layer = None
        plan_codes.append("validation_failed")
    if target_layer is None:
        plan_codes.append("source_changed")
    changes, change_errors = authoring_patch_changes_from_plan(plan)
    schema_errors = [*schema_errors, *change_errors]
    change_codes = authoring_change_refusal_codes(changes, fragments=fragments) if changes else []
    path_errors = authoring_change_path_errors(changes, fragments) if fragments else []
    value_errors = authoring_change_value_errors(changes, fragments) if fragments else []
    if path_errors or value_errors:
        plan_codes.append("validation_failed")
    authority_evidence = authoring_authority_evidence(
        layers,
        plan_authority=apply_authority,
        target_layer=target_layer,
        allow_configured=False,
    )
    if target_layer is None:
        effective = effective_config_from_layers(layers, fragments, requested_behavior="mutation") if fragments else {}
        validation_result = validation_result_from_effective(
            effective,
            projection_status="blocked",
            path_errors=[*schema_errors, *path_errors],
            value_errors=value_errors,
            blocking_change_codes=[*plan_codes, *change_codes],
        )
        refusal_codes = ordered_refusal_codes([*plan_codes, *change_codes, "partial_write_blocked"])
        return authoring_apply_result(
            plan,
            result="refused",
            refusal_codes=refusal_codes,
            authority_evidence=authority_evidence,
            validation_result=validation_result,
            virtual_effective=virtual_effective_with_status(effective, "blocked") if effective else None,
            current_fingerprint=current_fingerprint,
        )
    projected_target_layer = projected_layer(target_layer, changes)
    planned_source_diagnostics = layer_validation_diagnostics(
        projected_target_layer,
        fragments,
        requested_behavior="mutation",
    )
    projected_layers = [projected_target_layer if layer is target_layer else layer for layer in layers]
    virtual_effective = effective_config_from_layers(projected_layers, fragments, requested_behavior="mutation")
    validation_result = validation_result_from_effective(
        virtual_effective,
        projection_status="projected" if not schema_errors else "blocked",
        path_errors=[*schema_errors, *path_errors],
        value_errors=value_errors,
        blocking_change_codes=[*plan_codes, *change_codes],
        planned_source_diagnostics=planned_source_diagnostics,
    )
    refusal_codes = apply_refusal_codes_for_validation(
        plan_codes=[*plan_codes, *change_codes],
        schema_errors=schema_errors,
        authority_evidence=authority_evidence,
        validation_result=validation_result,
        virtual_effective=virtual_effective,
        source_category=target_layer.category,
        source_trusted=target_layer.trusted,
        identity_mismatch=source_metadata_mismatch(
            plan,
            target_layer,
            path_verified=identity_path_verified,
        ),
    )
    refusal_codes.extend(authoring_layer_refusal_codes(planned_source_diagnostics))
    refusal_codes = ordered_refusal_codes(refusal_codes)
    if refusal_codes:
        return authoring_apply_result(
            plan,
            result="refused",
            refusal_codes=refusal_codes,
            authority_evidence=authority_evidence,
            validation_result=validation_result,
            virtual_effective=virtual_effective_with_status(virtual_effective, "blocked"),
            current_fingerprint=current_fingerprint,
        )
    assert current_text is not None
    document = parse_toml_text(source_target, current_text)
    for change in changes:
        nested_set(document, authoring_path_parts(change), change["value"])
    next_text = render_toml_document(document)
    return write_authoring_apply_result(
        plan,
        source_target,
        next_text,
        authority_evidence=authority_evidence,
        validation_result=validation_result,
        virtual_effective=virtual_effective,
        current_fingerprint=current_fingerprint,
        validated_root=resolved_root,
        root_fd=root_fd,
        create_only=False,
    )


def config_apply_create_layer_plan(
    plan: dict[str, Any],
    layer_paths: list[Path],
    fragments: list[SchemaFragment],
    *,
    destination: Path,
    resolved_root: Path,
    root_fd: int,
    classified_layers: list[tuple[Path, Path | None]],
    identity_path_verified: bool,
    schema_errors: list[dict[str, Any]],
    plan_codes: list[str],
    apply_authority: str | None,
) -> dict[str, Any]:
    _ = layer_paths
    current_fingerprint = "absent"
    try:
        dest_stat = lstat_target_under_root_fd(destination, resolved_root, root_fd)
    except (ConfigError, OSError):
        current_fingerprint = "unreadable"
    else:
        if dest_stat is not None:
            try:
                current_fingerprint = source_fingerprint(
                    read_regular_text_no_follow(destination, validated_root=resolved_root, root_fd=root_fd)
                )
            except (ConfigError, OSError, UnicodeDecodeError):
                current_fingerprint = "unreadable"
    if current_fingerprint != plan.get("precondition_fingerprint"):
        plan_codes.append("source_changed")
    all_layer_paths: list[Path] = []
    text_overrides_by_index: dict[int, str] = {}
    try:
        for entry, pinned_in_root in classified_layers:
            slot_index = len(all_layer_paths)
            if pinned_in_root is not None:
                all_layer_paths.append(pinned_in_root)
                text_overrides_by_index[slot_index] = read_regular_text_no_follow(
                    pinned_in_root,
                    validated_root=resolved_root,
                    root_fd=root_fd,
                )
            else:
                all_layer_paths.append(entry)
        layers = load_layers(all_layer_paths, text_overrides_by_index=text_overrides_by_index)
    except (ConfigError, OSError, UnicodeDecodeError):
        layers = []
        plan_codes.append("validation_failed")
    payload = plan.get("change_payload", {})
    create_payload = payload.get("create_payload") if isinstance(payload, dict) else None
    if not isinstance(create_payload, dict):
        schema_errors.append({"path": "change_payload.create_payload", "detail": "required object"})
        create_payload = {}
    changes, change_errors = authoring_patch_changes_from_plan(plan)
    schema_errors = [*schema_errors, *change_errors]
    try:
        canonical_payload = create_layer_payload(
            plan["source_identity"]["name"], plan["source_category"], fragments, changes,
        )
        planned_layer = layer_from_create_payload(destination, canonical_payload, len(layers))
        # JSON comparison distinguishes boolean, integer, and float values that
        # Python container equality would otherwise consider interchangeable.
        if json.dumps(create_payload, sort_keys=True) != json.dumps(canonical_payload, sort_keys=True):
            schema_errors.append({
                "path": "change_payload.create_payload",
                "detail": "does not match reviewed changes and canonical layer metadata",
            })
    except (KeyError, ValueError, TypeError):
        schema_errors.append({"path": "change_payload.create_payload", "detail": "invalid layer metadata"})
        planned_layer = None
    change_codes = authoring_change_refusal_codes(changes, fragments=fragments) if changes else []
    authority_evidence = authoring_authority_evidence(
        layers,
        plan_authority=apply_authority,
        target_layer=planned_layer,
        allow_configured=False,
    )
    if planned_layer is None:
        virtual_effective = effective_config_from_layers(layers, fragments, requested_behavior="mutation") if fragments else {}
        validation_result = validation_result_from_effective(
            virtual_effective,
            projection_status="blocked",
            path_errors=schema_errors,
            blocking_change_codes=[*plan_codes, *change_codes],
        )
        refusal_codes = ordered_refusal_codes([*plan_codes, *change_codes, "validation_failed", "partial_write_blocked"])
        return authoring_apply_result(
            plan,
            result="refused",
            refusal_codes=refusal_codes,
            authority_evidence=authority_evidence,
            validation_result=validation_result,
            virtual_effective=virtual_effective_with_status(virtual_effective, "blocked") if virtual_effective else None,
            current_fingerprint=current_fingerprint,
        )
    path_errors = authoring_change_path_errors(changes, fragments)
    value_errors = authoring_change_value_errors(changes, fragments)
    planned_source_diagnostics = layer_validation_diagnostics(planned_layer, fragments, requested_behavior="mutation")
    virtual_effective = effective_config_from_layers([*layers, planned_layer], fragments, requested_behavior="mutation")
    validation_result = validation_result_from_effective(
        virtual_effective,
        projection_status="projected" if not schema_errors else "blocked",
        path_errors=[*schema_errors, *path_errors],
        value_errors=value_errors,
        blocking_change_codes=[*plan_codes, *change_codes],
        planned_source_diagnostics=planned_source_diagnostics,
    )
    refusal_codes = apply_refusal_codes_for_validation(
        plan_codes=[*plan_codes, *change_codes],
        schema_errors=schema_errors,
        authority_evidence=authority_evidence,
        validation_result=validation_result,
        virtual_effective=virtual_effective,
        source_category=planned_layer.category,
        source_trusted=planned_layer.trusted,
        identity_mismatch=source_metadata_mismatch(
            plan,
            planned_layer,
            path_verified=identity_path_verified,
        ),
    )
    refusal_codes.extend(authoring_layer_refusal_codes(planned_source_diagnostics))
    refusal_codes = ordered_refusal_codes(refusal_codes)
    if refusal_codes:
        return authoring_apply_result(
            plan,
            result="refused",
            refusal_codes=refusal_codes,
            authority_evidence=authority_evidence,
            validation_result=validation_result,
            virtual_effective=virtual_effective_with_status(virtual_effective, "blocked"),
            current_fingerprint=current_fingerprint,
        )
    return write_authoring_apply_result(
        plan,
        destination,
        render_toml_document(canonical_payload),
        authority_evidence=authority_evidence,
        validation_result=validation_result,
        virtual_effective=virtual_effective,
        current_fingerprint=current_fingerprint,
        validated_root=resolved_root,
        root_fd=root_fd,
        create_only=True,
    )


def write_authoring_apply_result(
    plan: dict[str, Any],
    path: Path,
    text: str,
    *,
    authority_evidence: dict[str, Any],
    validation_result: dict[str, Any],
    virtual_effective: dict[str, Any],
    current_fingerprint: str | None,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    validated_root: Path | None = None,
    root_fd: int | None = None,
    create_only: bool = False,
) -> dict[str, Any]:
    plan_kind = plan.get("plan_kind") if isinstance(plan.get("plan_kind"), str) else None
    source_target = path.as_posix()
    source_category = plan.get("source_category") if isinstance(plan.get("source_category"), str) else None
    forbidden_roots = tuple(forbidden_write_roots)

    def refused_apply(codes: list[str], *, fingerprint: str | None = current_fingerprint) -> dict[str, Any]:
        audit = authoring_apply_audit_record(
            plan_kind=plan_kind,
            source_target=source_target,
            source_category=source_category,
            authority_evidence=authority_evidence,
            decision="refused",
            result="refused",
            refusal_codes=codes,
        )
        return authoring_apply_result(
            plan,
            result="refused",
            refusal_codes=codes,
            authority_evidence=authority_evidence,
            validation_result=validation_result,
            virtual_effective=virtual_effective,
            current_fingerprint=fingerprint,
            audit_records=[audit],
        )

    def write_failed_apply(exc: OSError) -> dict[str, Any]:
        failure = {
            "source": source_target,
            "reason": exc.strerror if exc.strerror else str(exc),
        }
        audit = authoring_apply_audit_record(
            plan_kind=plan_kind,
            source_target=source_target,
            source_category=source_category,
            authority_evidence=authority_evidence,
            decision="write-failed",
            result="write-failed",
            refusal_codes=[],
        )
        return authoring_apply_result(
            plan,
            result="write-failed",
            refusal_codes=[],
            authority_evidence=authority_evidence,
            validation_result=validation_result,
            virtual_effective=virtual_effective,
            current_fingerprint=current_fingerprint,
            write_failures=[failure],
            audit_records=[audit],
        )

    latest_fingerprint = "absent"
    try:
        if root_fd is not None and validated_root is not None:
            target_exists = lstat_target_under_root_fd(path, validated_root, root_fd) is not None
        else:
            target_exists = os.path.lexists(path)
        if target_exists:
            latest_fingerprint = source_fingerprint(
                read_regular_text_no_follow(
                    path,
                    allowed_root=allowed_root,
                    forbidden_write_roots=forbidden_roots,
                    validated_root=validated_root,
                    root_fd=root_fd,
                )
            )
    except ConfigError:
        return refused_apply(["ownership_boundary_violation", "partial_write_blocked"])
    except OSError as exc:
        return write_failed_apply(exc)
    if current_fingerprint is not None and latest_fingerprint != current_fingerprint:
        return refused_apply(["source_changed"], fingerprint=latest_fingerprint)
    try:
        atomic_write_text(
            path,
            text,
            allowed_root=allowed_root,
            forbidden_write_roots=forbidden_roots,
            create_only=create_only,
            validated_root=validated_root,
            root_fd=root_fd,
        )
    except FileExistsError:
        return refused_apply(["source_changed"])
    except ConfigError:
        return refused_apply(["ownership_boundary_violation", "partial_write_blocked"])
    except OSError as exc:
        return write_failed_apply(exc)
    mutation_record = authoring_apply_audit_record(
        plan_kind=plan_kind,
        source_target=source_target,
        source_category=source_category,
        authority_evidence=authority_evidence,
        decision="applied",
        result="applied",
        refusal_codes=[],
        action="config authoring apply mutation",
        write_performed=True,
    )
    return authoring_apply_result(
        plan,
        result="applied",
        refusal_codes=[],
        authority_evidence=authority_evidence,
        validation_result=validation_result,
        virtual_effective=virtual_effective_with_status(virtual_effective, "projected"),
        current_fingerprint=current_fingerprint,
        audit_records=[mutation_record],
    )


MCP_FRAGMENT_BUILDERS: dict[str, Callable[[], SchemaFragment]] = {
    "issue_tracker_ops": issue_tracker_ops_fragment,
}
MCP_FRAGMENT_NAMES = sorted(MCP_FRAGMENT_BUILDERS)
SUPPORTED_CONTRACTS: tuple[str, ...] = tuple(
    sorted(
        (
            AUTHORING_PLAN_SCHEMA,
            SCHEMA_FRAGMENT_SCHEMA_VERSION,
            CAPABILITIES_SCHEMA_VERSION,
        )
    )
)


def mcp_array_schema(description: str) -> dict[str, Any]:
    return {
        "type": "array",
        "description": description,
        "items": {"type": "string"},
    }


def mcp_fragment_schema() -> dict[str, Any]:
    return {
        "type": "array",
        "description": "Built-in schema fragment names to register before evaluating Config.",
        "items": {"type": "string", "enum": MCP_FRAGMENT_NAMES},
        "minItems": 1,
        "uniqueItems": True,
    }


def mcp_fragment_paths_schema(*, min_items: int = 1) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "array",
        "description": "Explicit declarative schema fragment descriptor paths (.json or .toml) to register before evaluating Config.",
        "items": {"type": "string", "minLength": 1},
        "uniqueItems": True,
    }
    if min_items > 0:
        schema["minItems"] = min_items
    return schema


def mcp_fragment_selection_any_of() -> list[dict[str, Any]]:
    return [
        {"required": ["fragments"]},
        {"required": ["fragment_paths"]},
    ]


def mcp_requested_behavior_schema(default: str) -> dict[str, Any]:
    return {
        "type": "string",
        "enum": ["advisory", "mutation"],
        "default": default,
        "description": "Behavior to evaluate for Config safety and readiness.",
    }


def mcp_load_input_properties(*, default_requested_behavior: str) -> dict[str, Any]:
    return {
        "layer_paths": mcp_array_schema("Explicit authored TOML layer paths supplied by the caller."),
        "plain_handoff_paths": mcp_array_schema("Explicit plain handoff TOML paths to promote as session overrides."),
        "fragments": mcp_fragment_schema(),
        "fragment_paths": mcp_fragment_paths_schema(),
        "requested_behavior": mcp_requested_behavior_schema(default_requested_behavior),
    }


def mcp_object_schema(description: str) -> dict[str, Any]:
    return {
        "type": "object",
        "description": description,
        "additionalProperties": True,
    }


def mcp_output_schema(result_schema: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "tool": {"type": "string"},
            "operation": {"type": "string"},
            "cli_operation": {"type": "string"},
            "read_write_classification": {"type": "string"},
            "result": result_schema or {"type": "object"},
        },
        "required": ["tool", "operation", "cli_operation", "read_write_classification", "result"],
        "additionalProperties": True,
    }


def mcp_tool_spec(
    name: str,
    *,
    title: str,
    description: str,
    cli_operation: str,
    input_schema: dict[str, Any],
    read_write_classification: str,
    side_effects: list[str],
    approval_requirements: list[str],
    failure_modes: list[str],
    auth_source: str = "none",
    mutation_gate: str = "not mutation-capable",
    output_schema: dict[str, Any] | None = None,
    read_only: bool = True,
    destructive: bool = False,
    idempotent: bool = True,
) -> dict[str, Any]:
    annotations: dict[str, Any] = {
        "readOnlyHint": read_only,
        "openWorldHint": False,
    }
    if not read_only:
        annotations["destructiveHint"] = destructive
        annotations["idempotentHint"] = idempotent
    return {
        "name": name,
        "title": title,
        "description": description,
        "inputSchema": input_schema,
        "outputSchema": mcp_output_schema(output_schema),
        "annotations": annotations,
        "x-agentworks": {
            "cli_operation": cli_operation,
            "read_write_classification": read_write_classification,
            "auth_source": auth_source,
            "approval_requirements": approval_requirements,
            "side_effects": side_effects,
            "mutation_gate": mutation_gate,
            "failure_modes": failure_modes,
        },
    }


def mcp_authoring_change_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["path", "value"],
        "properties": {
            "path": {
                "type": "string",
                "description": "Namespace-qualified Config field path such as issue_tracker_ops.mode.",
            },
            "value": {
                "description": "JSON-compatible value to place at the Config field path.",
            },
        },
        "additionalProperties": False,
    }


def mcp_authoring_change_array_schema() -> dict[str, Any]:
    return {
        "type": "array",
        "items": {"$ref": "#/$defs/authoringChange"},
        "minItems": 1,
    }


def mcp_authoring_plan_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": [
            "schema",
            "operation",
            "plan_surface",
            "plan_kind",
            "source_target",
            "source_category",
            "source_identity",
            "precondition_fingerprint",
            "change_payload",
            "authority_evidence",
            "validation_result",
            "virtual_post_change_effective_config",
            "audit_preview",
            "refusal_codes",
            "durability_classification",
        ],
        "properties": {
            "schema": {"const": AUTHORING_PLAN_SCHEMA},
            "operation": {"enum": ["config patch", "create-layer"]},
            "plan_surface": {"const": "reviewed-plan"},
            "plan_kind": {"enum": ["patch-layer", "create-layer"]},
            "source_target": {"type": "string"},
            "source_category": {"type": "string"},
            "source_identity": {"type": ["object", "null"]},
            "precondition_fingerprint": {"type": ["string", "null"]},
            "change_payload": {"type": "object"},
            "authority_evidence": {"type": "object"},
            "validation_result": {"type": "object"},
            "virtual_post_change_effective_config": {"type": "object"},
            "audit_preview": {"type": "object"},
            "refusal_codes": {"type": "array", "items": {"type": "string"}},
            "durability_classification": {"type": "string"},
            "rationale": {"type": "string"},
        },
        "additionalProperties": True,
    }


def mcp_authoring_proposal_output_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": [
            "operation",
            "plan_surface",
            "source_target",
            "affected_namespaces",
            "affected_fields",
            "possible_target_categories",
            "candidates",
            "path_errors",
            "value_errors",
            "refusal_codes",
        ],
        "properties": {
            "operation": {"const": "config propose"},
            "plan_surface": {"const": "proposal"},
            "source_target": {"type": "null"},
            "affected_namespaces": {"type": "array", "items": {"type": "string"}},
            "affected_fields": {"type": "array", "items": {"type": "string"}},
            "possible_target_categories": {"type": "array", "items": {"enum": AUTHORING_TARGET_CATEGORIES}},
            "candidates": {"type": "array", "items": {"type": "object"}},
            "path_errors": {"type": "array", "items": {"type": "object"}},
            "value_errors": {"type": "array", "items": {"type": "object"}},
            "refusal_codes": {"type": "array", "items": {"type": "string"}},
        },
        "additionalProperties": True,
    }


def mcp_authoring_plan_output_schema(plan_kind: str) -> dict[str, Any]:
    operation = "config patch" if plan_kind == "patch-layer" else "create-layer"
    return {
        **mcp_authoring_plan_schema(),
        "properties": {
            **mcp_authoring_plan_schema()["properties"],
            "operation": {"const": operation},
            "plan_kind": {"const": plan_kind},
        },
    }


def mcp_authoring_apply_output_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["operation", "plan_schema", "plan_kind", "source_target", "applied", "result", "refusal_codes", "audit_records"],
        "properties": {
            "operation": {"const": "config apply"},
            "plan_schema": {"const": AUTHORING_PLAN_SCHEMA},
            "plan_kind": {"enum": ["patch-layer", "create-layer"]},
            "source_target": {"type": "string"},
            "applied": {"type": "boolean"},
            "result": {"enum": ["applied", "refused", "blocked", "write-failed"]},
            "refusal_codes": {"type": "array", "items": {"type": "string"}},
            "validation_result": {"type": "object"},
            "audit_records": {"type": "array", "items": {"type": "object"}},
        },
        "additionalProperties": True,
    }


def mcp_capabilities_output_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": [
            "schema_version",
            "equipment_id",
            "version",
            "supported_contracts",
            "supported_surfaces",
            "auto_install_supported",
            "supported_operations",
            "read_write_classifications",
            "operation_map",
            "config_capabilities",
        ],
        "properties": {
            "schema_version": {"const": CAPABILITIES_SCHEMA_VERSION},
            "equipment_id": {"type": "string"},
            "version": {"type": "string"},
            "supported_contracts": {"type": "array", "items": {"type": "string"}},
            "supported_surfaces": {"type": "array", "items": {"type": "string"}},
            "auto_install_supported": {"type": "boolean"},
            "supported_operations": {
                "type": "object",
                "required": ["cli", "mcp"],
                "properties": {
                    "cli": {"type": "array", "items": {"type": "string"}},
                    "mcp": {"type": "array", "items": {"type": "string"}},
                },
                "additionalProperties": False,
            },
            "read_write_classifications": {
                "type": "object",
                "additionalProperties": {"type": "string"},
            },
            "operation_map": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["cli_operation", "mcp_tool", "read_write_classification", "read_only"],
                    "properties": {
                        "cli_operation": {"type": "string"},
                        "mcp_tool": {"type": "string"},
                        "read_write_classification": {"type": "string"},
                        "read_only": {"type": "boolean"},
                    },
                    "additionalProperties": False,
                },
            },
            "config_capabilities": {
                "type": "object",
                "required": [
                    "builtin_fragments",
                    "explicit_load_only",
                    "ambient_discovery_supported",
                    "provider_value_resolution",
                ],
                "properties": {
                    "builtin_fragments": {"type": "array", "items": {"type": "string"}},
                    "explicit_load_only": {"type": "boolean"},
                    "ambient_discovery_supported": {"type": "boolean"},
                    "provider_value_resolution": {"type": "boolean"},
                },
                "additionalProperties": False,
            },
        },
        "additionalProperties": False,
    }


def mcp_tool_definitions() -> list[dict[str, Any]]:
    load_properties = mcp_load_input_properties(default_requested_behavior="advisory")
    validate_properties = mcp_load_input_properties(default_requested_behavior="mutation")
    authoring_defs = {"authoringChange": mcp_authoring_change_schema()}
    return [
        mcp_tool_spec(
            "config.capabilities",
            title="Config Capabilities",
            description="Report canonical Agent Equipment Config identity, synchronized version, supported contract schemas, operation surfaces, and read/write classifications without reading or writing config files.",
            cli_operation="config capabilities",
            input_schema={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            output_schema=mcp_capabilities_output_schema(),
            read_write_classification="read-only",
            side_effects=[],
            approval_requirements=[],
            failure_modes=["input validation failure"],
        ),
        mcp_tool_spec(
            "config.resolve",
            title="Config Resolve",
            description="Resolve effective Agent Equipment Config with provenance, diagnostics, safety status, and enforcement evidence.",
            cli_operation="config resolve",
            input_schema={
                "type": "object",
                "properties": load_properties,
                "anyOf": mcp_fragment_selection_any_of(),
                "additionalProperties": False,
            },
            read_write_classification="read-only",
            side_effects=[],
            approval_requirements=[],
            failure_modes=["input validation failure", "config parse failure", "schema fragment validation failure", "schema conflict", "policy diagnostic"],
        ),
        mcp_tool_spec(
            "config.propose",
            title="Config Propose",
            description="Produce target-agnostic candidate Agent Equipment Config authoring changes without selecting or writing a source.",
            cli_operation="config propose",
            input_schema={
                "type": "object",
                "$defs": authoring_defs,
                "properties": {
                    "fragments": mcp_fragment_schema(),
                    "fragment_paths": mcp_fragment_paths_schema(),
                    "changes": mcp_authoring_change_array_schema(),
                    "rationale": {"type": "string"},
                },
                "required": ["changes"],
                "anyOf": mcp_fragment_selection_any_of(),
                "additionalProperties": False,
            },
            output_schema=mcp_authoring_proposal_output_schema(),
            read_write_classification="read-only",
            side_effects=[],
            approval_requirements=[],
            failure_modes=[
                "MCP input validation failure",
                "unknown fragment",
                "schema fragment validation failure",
                "malformed change path",
                "unknown schema namespace or field",
                "invalid value",
                "non-deterministic duplicate paths",
                "direct secret value",
                "provider credential material",
                "provider mutation attempt",
            ],
        ),
        mcp_tool_spec(
            "config.patch",
            title="Config Patch",
            description="Turn reviewed changes into a read-only patch-layer authoring plan artifact for one eligible existing source.",
            cli_operation="config patch",
            input_schema={
                "type": "object",
                "$defs": authoring_defs,
                "properties": {
                    "layer_paths": {**mcp_array_schema("Explicit authored TOML layer paths supplied by the caller."), "minItems": 1},
                    "fragments": mcp_fragment_schema(),
                    "fragment_paths": mcp_fragment_paths_schema(),
                    "source_target": {"type": "string"},
                    "changes": mcp_authoring_change_array_schema(),
                    "plan_authority": {"type": "string", "enum": ["operator"]},
                    "requested_behavior": mcp_requested_behavior_schema("mutation"),
                    "rationale": {"type": "string"},
                },
                "required": ["layer_paths", "source_target", "changes"],
                "anyOf": mcp_fragment_selection_any_of(),
                "additionalProperties": False,
            },
            output_schema=mcp_authoring_plan_output_schema("patch-layer"),
            read_write_classification="read-only policy decision",
            auth_source="optional per-call plan_authority or configured config_authoring_plan Policy Authority",
            side_effects=["local source reads only"],
            approval_requirements=["human or harness review required before config.apply"],
            failure_modes=[
                "MCP input validation failure",
                "config parse failure",
                "unknown fragment",
                "schema fragment validation failure",
                "target not present in explicit layer_paths",
                "ineligible source category",
                "untrusted source",
                "missing plan authority",
                "safety status blocking",
                "planned-source validation failure",
                "secret-boundary violation",
                "ownership-boundary violation",
                "non-deterministic duplicate paths",
                "unsupported source categories",
            ],
        ),
        mcp_tool_spec(
            "config.create_layer",
            title="Config Create Layer",
            description="Turn reviewed changes into a read-only create-layer authoring plan artifact for a new eligible local source.",
            cli_operation="create-layer",
            input_schema={
                "type": "object",
                "$defs": authoring_defs,
                "properties": {
                    "destination": {"type": "string"},
                    "layer_name": {"type": "string", "enum": LAYER_PRECEDENCE},
                    "source_category": {"type": "string", "enum": AUTHORING_TARGET_CATEGORIES},
                    "fragments": mcp_fragment_schema(),
                    "fragment_paths": mcp_fragment_paths_schema(),
                    "changes": mcp_authoring_change_array_schema(),
                    "layer_paths": mcp_array_schema("Existing explicit layers used only to build virtual effective Config."),
                    "plan_authority": {"type": "string", "enum": ["operator"]},
                    "requested_behavior": mcp_requested_behavior_schema("mutation"),
                    "rationale": {"type": "string"},
                },
                "required": ["destination", "layer_name", "source_category", "changes"],
                "anyOf": mcp_fragment_selection_any_of(),
                "additionalProperties": False,
            },
            output_schema=mcp_authoring_plan_output_schema("create-layer"),
            read_write_classification="read-only policy decision",
            auth_source="optional per-call plan_authority or configured config_authoring_plan Policy Authority",
            side_effects=["local destination existence check", "explicit local source reads only"],
            approval_requirements=["human or harness review required before config.apply"],
            failure_modes=[
                "MCP input validation failure",
                "destination already exists",
                "unsupported destination category",
                "unknown fragment",
                "schema fragment validation failure",
                "malformed change path",
                "missing plan authority",
                "safety status blocking",
                "planned-source validation failure",
                "secret-boundary violation",
                "ownership-boundary violation",
                "provider mutation attempt",
                "non-deterministic duplicate paths",
                "unsupported source categories",
            ],
        ),
        mcp_tool_spec(
            "config.apply",
            title="Config Apply",
            description="Apply a reviewed Agent Equipment Config authoring plan artifact after caller intent, operator confirmation, target containment, and policy-layer gates pass.",
            cli_operation="config apply",
            input_schema={
                "type": "object",
                "$defs": {"authoringPlanArtifact": mcp_authoring_plan_schema()},
                "properties": {
                    "plan": {"$ref": "#/$defs/authoringPlanArtifact"},
                    "apply_authority": {
                        "type": "string",
                        "enum": ["operator"],
                        "description": "Caller intent marker for local Config writes; actual write authorization comes from operator confirmation (such as the guard hook ask prompt) or direct CLI operator execution.",
                    },
                    "layer_paths": mcp_array_schema(
                        "Optional explicit authored TOML layer paths evaluated alongside the target so Policy Authority locks in other layers are enforced when supplied at apply time."
                    ),
                    "fragment_paths": mcp_fragment_paths_schema(min_items=0),
                },
                "required": ["plan", "apply_authority"],
                "additionalProperties": False,
            },
            output_schema=mcp_authoring_apply_output_schema(),
            read_write_classification="local write",
            auth_source="caller intent marker apply_authority plus operator confirmation",
            side_effects=["eligible local TOML source rewrite"],
            approval_requirements=["explicit operator or host approval before mutation-capable call"],
            failure_modes=[
                "MCP input validation failure",
                "malformed plan artifact",
                "schema fragment validation failure",
                "unsupported_plan_kind",
                "missing apply authority",
                "source category ineligible",
                "source untrusted",
                "ownership boundary violation",
                "source_changed",
                "safety status blocking",
                "validation failure",
                "secret-boundary violation",
                "provider mutation attempt",
                "partial_write_blocked",
                "local filesystem write failure",
            ],
            mutation_gate="reviewed plan artifact schema, implemented plan kind, eligible source category, trusted provenance, write-target containment (.toml under operator-anchored root without symlinks), source ownership, caller intent marker apply_authority with operator confirmation, matching precondition fingerprint, valid planned source shape, usable virtual post-change effective Config across supplied layer_paths, secret-boundary validation, all-or-nothing refusal handling, atomic local write, and mutation audit emission",
            read_only=False,
            destructive=True,
            idempotent=False,
        ),
        mcp_tool_spec(
            "config.validate",
            title="Config Validate",
            description="Validate Agent Equipment Config readiness without returning full effective Config by default.",
            cli_operation="config validate",
            input_schema={
                "type": "object",
                "properties": {
                    **validate_properties,
                    "include_effective_config": {
                        "type": "boolean",
                        "default": False,
                        "description": "Include full effective Config output in addition to the low-noise report.",
                    },
                },
                "anyOf": mcp_fragment_selection_any_of(),
                "additionalProperties": False,
            },
            read_write_classification="read-only",
            side_effects=[],
            approval_requirements=[],
            failure_modes=["input validation failure", "config parse failure", "schema fragment validation failure", "blocking validation", "policy diagnostic"],
        ),
        mcp_tool_spec(
            "config.diff",
            title="Config Diff",
            description="Compare two effective Config JSON objects and report value, diagnostic, and safety-status changes.",
            cli_operation="config diff",
            input_schema={
                "type": "object",
                "properties": {
                    "before": mcp_object_schema("Effective Config output or an effective section before the change."),
                    "after": mcp_object_schema("Effective Config output or an effective section after the change."),
                },
                "required": ["before", "after"],
                "additionalProperties": False,
            },
            read_write_classification="read-only",
            side_effects=[],
            approval_requirements=[],
            failure_modes=["input validation failure", "malformed effective Config input"],
        ),
        mcp_tool_spec(
            "onboard.config",
            title="Onboard Config",
            description="Return first-run, resume, restart, or revise planning output for Agent Equipment Config.",
            cli_operation="onboard config",
            input_schema={
                "type": "object",
                "properties": {
                    **load_properties,
                    "shared_config_present": {
                        "type": "boolean",
                        "default": True,
                        "description": "Whether shared Config is present for the onboarding run.",
                    },
                    "onboarding_state": {
                        "type": "string",
                        "enum": sorted(ONBOARDING_STATES),
                        "default": "first-run",
                    },
                    "revise_sections": mcp_array_schema("Config namespaces selected for revise-planning output."),
                },
                "anyOf": mcp_fragment_selection_any_of(),
                "additionalProperties": False,
            },
            read_write_classification="read-only",
            side_effects=[],
            approval_requirements=[],
            failure_modes=["input validation failure", "config parse failure", "schema fragment validation failure", "unknown revise section", "policy diagnostic"],
        ),
        mcp_tool_spec(
            "migrate.config_preview",
            title="Migrate Config Preview",
            description="Preview registered Config migrations, refusals, and audit evidence without rewriting source files.",
            cli_operation="migrate config preview",
            input_schema={
                "type": "object",
                "properties": {
                    "layer_paths": mcp_array_schema("Explicit authored TOML layer paths supplied by the caller."),
                    "fragments": mcp_fragment_schema(),
                    "fragment_paths": mcp_fragment_paths_schema(),
                },
                "required": ["layer_paths"],
                "anyOf": mcp_fragment_selection_any_of(),
                "additionalProperties": False,
            },
            read_write_classification="read-only",
            side_effects=[],
            approval_requirements=[],
            failure_modes=["input validation failure", "config parse failure", "schema fragment validation failure", "migration refusal", "policy diagnostic"],
        ),
        mcp_tool_spec(
            "migrate.config_apply",
            title="Migrate Config Apply",
            description="Apply registered Config migrations to eligible local TOML sources after caller intent, operator confirmation, target containment, and audit gates pass.",
            cli_operation="migrate config apply",
            input_schema={
                "type": "object",
                "properties": {
                    "layer_paths": mcp_array_schema("Explicit authored TOML layer paths supplied by the caller."),
                    "fragments": mcp_fragment_schema(),
                    "fragment_paths": mcp_fragment_paths_schema(),
                    "apply_authority": {
                        "type": "string",
                        "enum": ["operator"],
                        "description": "Caller intent marker for writing eligible migration targets; actual write authorization comes from operator confirmation (such as the guard hook ask prompt) or direct CLI operator execution.",
                    },
                },
                "required": ["layer_paths", "apply_authority"],
                "anyOf": mcp_fragment_selection_any_of(),
                "additionalProperties": False,
            },
            read_write_classification="local write",
            auth_source="caller intent marker apply_authority plus operator confirmation",
            side_effects=["eligible local TOML source rewrite"],
            approval_requirements=["explicit operator or host approval before mutation-capable call"],
            failure_modes=[
                "input validation failure",
                "config parse failure",
                "schema fragment validation failure",
                "missing migration apply authority",
                "ineligible source refusal",
                "source precondition failure",
                "partial local write failure",
            ],
            mutation_gate="eligible source category, trusted provenance, write-target containment (.toml under operator-anchored root without symlinks), usable projected Config, caller intent marker apply_authority with operator confirmation, and source precondition check",
            read_only=False,
            destructive=True,
            idempotent=False,
        ),
    ]


def mcp_tool_definition_by_name() -> dict[str, dict[str, Any]]:
    return {tool["name"]: tool for tool in mcp_tool_definitions()}


def config_capabilities() -> dict[str, Any]:
    tools = sorted(mcp_tool_definitions(), key=lambda item: item["name"])
    cli_operations = sorted(tool["x-agentworks"]["cli_operation"] for tool in tools)
    mcp_operations = [tool["name"] for tool in tools]
    read_write_classifications = {
        tool["name"]: tool["x-agentworks"]["read_write_classification"]
        for tool in tools
    }
    operation_map = [
        {
            "cli_operation": tool["x-agentworks"]["cli_operation"],
            "mcp_tool": tool["name"],
            "read_write_classification": tool["x-agentworks"]["read_write_classification"],
            "read_only": bool(tool["annotations"]["readOnlyHint"]),
        }
        for tool in tools
    ]
    return {
        "schema_version": CAPABILITIES_SCHEMA_VERSION,
        "equipment_id": EQUIPMENT_ID,
        "version": EQUIPMENT_VERSION,
        "supported_contracts": list(SUPPORTED_CONTRACTS),
        "supported_surfaces": ["cli", "mcp"],
        "auto_install_supported": False,
        "supported_operations": {
            "cli": cli_operations,
            "mcp": mcp_operations,
        },
        "read_write_classifications": read_write_classifications,
        "operation_map": operation_map,
        "config_capabilities": {
            "builtin_fragments": list(MCP_FRAGMENT_NAMES),
            "explicit_load_only": True,
            "ambient_discovery_supported": False,
            "provider_value_resolution": False,
        },
    }


def mcp_resolve_schema_ref(schema: dict[str, Any], root_schema: dict[str, Any]) -> dict[str, Any]:
    ref = schema.get("$ref")
    if not isinstance(ref, str):
        return schema
    prefix = "#/$defs/"
    if not ref.startswith(prefix):
        raise ConfigError(f"unsupported schema reference {ref!r}")
    name = ref[len(prefix):]
    defs = root_schema.get("$defs", {})
    if not isinstance(defs, dict) or not isinstance(defs.get(name), dict):
        raise ConfigError(f"unknown schema reference {ref!r}")
    return defs[name]


def mcp_json_type_matches(value: Any, expected_type: str) -> bool:
    if expected_type == "object":
        return isinstance(value, dict)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "null":
        return value is None
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return True


def mcp_type_description(expected_type: str | list[str]) -> str:
    if isinstance(expected_type, list):
        return " or ".join(expected_type)
    return expected_type


def mcp_validate_schema_value(
    schema: dict[str, Any],
    value: Any,
    path: str,
    *,
    tool_name: str,
    root_schema: dict[str, Any] | None = None,
) -> None:
    root_schema = root_schema or schema
    schema = mcp_resolve_schema_ref(schema, root_schema)
    if "const" in schema and value != schema["const"]:
        raise ConfigError(f"{path} must be {schema['const']!r}")
    expected_type = schema.get("type")
    if isinstance(expected_type, list):
        matched_type = next((item for item in expected_type if mcp_json_type_matches(value, item)), None)
        if matched_type is None:
            raise ConfigError(f"{path} must be {mcp_type_description(expected_type)}")
        if matched_type == "null":
            return
        expected_type = matched_type
    if expected_type == "object":
        if not isinstance(value, dict):
            raise ConfigError(f"{path} must be an object")
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value or value[key] is None:
                if path == "arguments":
                    raise ConfigError(f"{key} is required for {tool_name}")
                raise ConfigError(f"{path}.{key} is required")
        if schema.get("additionalProperties") is False:
            unknown_keys = sorted(set(value) - set(properties))
            if unknown_keys:
                if path == "arguments":
                    raise ConfigError(f"unknown argument(s) for {tool_name}: {', '.join(unknown_keys)}")
                raise ConfigError(f"{path} contains unknown field(s): {', '.join(unknown_keys)}")
        any_of = schema.get("anyOf")
        if isinstance(any_of, list) and any_of:
            matched_branch = False
            options: list[str] = []
            for branch in any_of:
                if not isinstance(branch, dict) or set(branch) != {"required"}:
                    raise ConfigError(f"unsupported anyOf branch schema for {tool_name}")
                branch_required = branch.get("required")
                if (
                    not isinstance(branch_required, list)
                    or not branch_required
                    or not all(isinstance(key, str) and key for key in branch_required)
                ):
                    raise ConfigError(f"unsupported anyOf branch schema for {tool_name}")
                options.append(" and ".join(branch_required))
                if all(key in value and value[key] is not None for key in branch_required):
                    matched_branch = True
            if not matched_branch:
                if options and path == "arguments":
                    raise ConfigError(f"at least one of {' or '.join(options)} is required for {tool_name}")
                raise ConfigError(f"{path} did not satisfy any required input combination")
        for key, item in value.items():
            property_schema = properties.get(key)
            if property_schema is not None:
                mcp_validate_schema_value(property_schema, item, f"{path}.{key}", tool_name=tool_name, root_schema=root_schema)
        return
    if expected_type == "array":
        if not isinstance(value, list):
            raise ConfigError(f"{path} must be an array")
        minimum_items = schema.get("minItems")
        if isinstance(minimum_items, int) and len(value) < minimum_items:
            raise ConfigError(f"{path} must contain at least {minimum_items} item(s)")
        if schema.get("uniqueItems") is True:
            seen: set[str] = set()
            duplicate_items: list[Any] = []
            for item in value:
                try:
                    marker = json.dumps(item, sort_keys=True, separators=(",", ":"))
                except TypeError:
                    marker = repr(item)
                if marker in seen and item not in duplicate_items:
                    duplicate_items.append(item)
                seen.add(marker)
            if duplicate_items:
                duplicates = ", ".join(str(item) for item in duplicate_items)
                raise ConfigError(f"{path} must not contain duplicate item(s): {duplicates}")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                mcp_validate_schema_value(item_schema, item, f"{path}[{index}]", tool_name=tool_name, root_schema=root_schema)
    elif expected_type == "string":
        if not isinstance(value, str):
            raise ConfigError(f"{path} must be a string")
        minimum_length = schema.get("minLength")
        if isinstance(minimum_length, int) and len(value) < minimum_length:
            raise ConfigError(f"{path} must be at least {minimum_length} character(s) long")
    elif expected_type == "boolean":
        if not isinstance(value, bool):
            raise ConfigError(f"{path} must be a boolean")
    elif expected_type == "null":
        if value is not None:
            raise ConfigError(f"{path} must be null")
    enum_values = schema.get("enum")
    if isinstance(enum_values, list) and value not in enum_values:
        raise ConfigError(f"{path} must be one of {enum_values!r}")


def mcp_validate_arguments(tool: dict[str, Any], arguments: dict[str, Any]) -> None:
    mcp_validate_schema_value(tool["inputSchema"], arguments, "arguments", tool_name=tool["name"])


def mcp_raw_path_list(arguments: dict[str, Any], key: str) -> list[str]:
    values = arguments.get(key, [])
    if values is None:
        values = []
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ConfigError(f"{key} must be a list of paths")
    for value in values:
        if "\x00" in value:
            raise ConfigError(f"{key} must not contain NUL bytes")
    return list(values)


def mcp_path_list(arguments: dict[str, Any], key: str) -> list[Path]:
    return [Path(value) for value in mcp_raw_path_list(arguments, key)]


def mcp_string_list(arguments: dict[str, Any], key: str) -> list[str]:
    values = arguments.get(key, [])
    if values is None:
        values = []
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ConfigError(f"{key} must be a list of strings")
    return values


def mcp_bool(arguments: dict[str, Any], key: str, default: bool) -> bool:
    value = arguments.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"{key} must be a boolean")
    return value


def mcp_requested_behavior(arguments: dict[str, Any], default: str) -> str:
    value = arguments.get("requested_behavior", default)
    if value not in {"advisory", "mutation"}:
        raise ConfigError("requested_behavior must be 'advisory' or 'mutation'")
    return str(value)


MCP_FRAGMENT_LOAD_ERROR = "schema fragment validation failed: invalid schema fragment"


def mcp_fragments(arguments: dict[str, Any], *, required: bool = True) -> list[SchemaFragment]:
    names = mcp_string_list(arguments, "fragments")
    raw_fragment_paths = mcp_string_list(arguments, "fragment_paths")
    if required and not names and not raw_fragment_paths:
        raise ConfigError("MCP Config tools require at least one schema fragment via fragments or fragment_paths")
    fragments: list[SchemaFragment] = []
    for name in names:
        builder = MCP_FRAGMENT_BUILDERS.get(name)
        if builder is None:
            raise ConfigError(f"unknown schema fragment {name!r}")
        fragments.append(builder())
    for raw_path in raw_fragment_paths:
        try:
            if "\x00" in raw_path:
                raise ConfigError("fragment_paths must not contain NUL bytes")
            fragments.append(load_schema_fragment(Path(raw_path)))
        except (ConfigError, OSError, ValueError) as exc:
            raise ConfigError(MCP_FRAGMENT_LOAD_ERROR) from exc
    return validate_registered_fragments(fragments)


def mcp_apply_authority(arguments: dict[str, Any]) -> str | None:
    value = arguments.get("apply_authority")
    if value is None:
        return None
    if value != "operator":
        raise ConfigError("apply_authority must be 'operator'")
    return str(value)


def mcp_authoring_changes(arguments: dict[str, Any]) -> list[dict[str, Any]]:
    changes = arguments.get("changes")
    if not isinstance(changes, list):
        raise ConfigError("changes must be an array")
    parsed: list[dict[str, Any]] = []
    for index, change in enumerate(changes):
        if not isinstance(change, dict):
            raise ConfigError(f"changes[{index}] must be an object")
        path = change.get("path")
        if not isinstance(path, str):
            raise ConfigError(f"changes[{index}].path must be a string")
        if "value" not in change:
            raise ConfigError(f"changes[{index}].value is required")
        parsed.append({"path": path, "value": change["value"]})
    return parsed


def mcp_call_summary(tool_name: str, payload: dict[str, Any]) -> str:
    if payload.get("schema_version") == CAPABILITIES_SCHEMA_VERSION:
        return f"{tool_name}: equipment_id={payload.get('equipment_id')} version={payload.get('version')}"
    if payload.get("operation") == "config propose":
        return f"{tool_name}: candidates={len(payload.get('candidates', []))} refusals={len(payload.get('refusal_codes', []))}"
    if payload.get("plan_surface") == "reviewed-plan":
        return f"{tool_name}: plan_kind={payload.get('plan_kind')} refusals={len(payload.get('refusal_codes', []))}"
    if payload.get("operation") == "config apply":
        return f"{tool_name}: result={payload.get('result')} applied={payload.get('applied')} refusals={len(payload.get('refusal_codes', []))}"
    if "passed" in payload:
        return f"{tool_name}: passed={payload['passed']} safety_status={payload.get('safety_status')}"
    if "safety_status" in payload:
        return f"{tool_name}: safety_status={payload['safety_status']}"
    if "applied" in payload:
        return f"{tool_name}: mode={payload.get('mode')} applied={payload['applied']} refusals={len(payload.get('refusals', []))}"
    if "onboarding_status" in payload:
        return f"{tool_name}: onboarding_status={payload['onboarding_status']}"
    if "changes" in payload:
        return f"{tool_name}: changes={len(payload['changes'])}"
    return f"{tool_name}: completed"


def mcp_call_result(tool: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    metadata = tool["x-agentworks"]
    structured = {
        "tool": tool["name"],
        "operation": tool["name"],
        "cli_operation": metadata["cli_operation"],
        "read_write_classification": metadata["read_write_classification"],
        "result": redact_for_cli(payload),
    }
    return {
        "content": [{"type": "text", "text": mcp_call_summary(tool["name"], payload)}],
        "structuredContent": structured,
    }


def mcp_error_result(tool_or_name: dict[str, Any] | str, message: str) -> dict[str, Any]:
    if isinstance(tool_or_name, dict):
        tool_name = tool_or_name["name"]
        metadata = tool_or_name["x-agentworks"]
        cli_operation = metadata["cli_operation"]
        read_write_classification = metadata["read_write_classification"]
    else:
        tool_name = tool_or_name
        cli_operation = "unknown"
        read_write_classification = "unknown"
    error = {
        "kind": "tool_error",
        "message": message,
    }
    return {
        "content": [{"type": "text", "text": f"{tool_name}: error: {message}"}],
        "structuredContent": {
            "tool": tool_name,
            "operation": tool_name,
            "cli_operation": cli_operation,
            "read_write_classification": read_write_classification,
            "result": {"error": error},
            "error": error,
        },
        "isError": True,
    }


def call_mcp_tool(
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    allowed_root: Path | None = None,
    forbidden_write_roots: Iterable[Path] = (),
    expected_root_identity: tuple[int, int] | None = None,
    root_pin_error: str | None = None,
) -> dict[str, Any]:
    tool = mcp_tool_definition_by_name().get(name)
    if tool is None:
        return mcp_error_result(name, f"unknown MCP Config tool {name!r}")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return mcp_error_result(tool, "arguments must be an object")
    try:
        if root_pin_error is not None and name in {
            "config.patch",
            "config.create_layer",
            "config.apply",
            "migrate.config_apply",
        }:
            raise ConfigError(root_pin_error)
        mcp_validate_arguments(tool, arguments)
        if name == "config.capabilities":
            payload = config_capabilities()
        elif name == "config.resolve":
            payload = effective_config(
                mcp_path_list(arguments, "layer_paths"),
                mcp_fragments(arguments),
                requested_behavior=mcp_requested_behavior(arguments, "advisory"),
                plain_handoff_paths=mcp_path_list(arguments, "plain_handoff_paths"),
            )
        elif name == "config.propose":
            payload = config_proposal(
                mcp_authoring_changes(arguments),
                mcp_fragments(arguments),
                rationale=arguments.get("rationale") if isinstance(arguments.get("rationale"), str) else None,
            )
        elif name == "config.patch":
            plan_authority = arguments.get("plan_authority")
            payload = config_patch_plan(
                mcp_path_list(arguments, "layer_paths"),
                mcp_fragments(arguments),
                source_target=str(arguments["source_target"]),
                changes=mcp_authoring_changes(arguments),
                plan_authority=str(plan_authority) if isinstance(plan_authority, str) else None,
                requested_behavior=mcp_requested_behavior(arguments, "mutation"),
                rationale=arguments.get("rationale") if isinstance(arguments.get("rationale"), str) else None,
                allowed_root=allowed_root,
                forbidden_write_roots=forbidden_write_roots,
                expected_root_identity=expected_root_identity,
            )
        elif name == "config.create_layer":
            plan_authority = arguments.get("plan_authority")
            payload = create_layer_plan(
                mcp_path_list(arguments, "layer_paths"),
                mcp_fragments(arguments),
                destination=str(arguments["destination"]),
                layer_name=str(arguments["layer_name"]),
                source_category=str(arguments["source_category"]),
                changes=mcp_authoring_changes(arguments),
                plan_authority=str(plan_authority) if isinstance(plan_authority, str) else None,
                requested_behavior=mcp_requested_behavior(arguments, "mutation"),
                rationale=arguments.get("rationale") if isinstance(arguments.get("rationale"), str) else None,
                allowed_root=allowed_root,
                forbidden_write_roots=forbidden_write_roots,
                expected_root_identity=expected_root_identity,
            )
        elif name == "config.apply":
            plan = arguments.get("plan")
            if not isinstance(plan, dict):
                raise ConfigError("plan must be an authoring plan artifact object")
            payload = config_apply_plan(
                plan,
                mcp_path_list(arguments, "layer_paths"),
                mcp_fragments(arguments, required=False),
                apply_authority=mcp_apply_authority(arguments),
                allowed_root=allowed_root,
                forbidden_write_roots=forbidden_write_roots,
                expected_root_identity=expected_root_identity,
            )
        elif name == "config.validate":
            payload = config_validation_report(
                mcp_path_list(arguments, "layer_paths"),
                mcp_fragments(arguments),
                requested_behavior=mcp_requested_behavior(arguments, "mutation"),
                plain_handoff_paths=mcp_path_list(arguments, "plain_handoff_paths"),
                include_effective_config=mcp_bool(arguments, "include_effective_config", False),
            )
        elif name == "config.diff":
            before = arguments.get("before")
            after = arguments.get("after")
            if not isinstance(before, dict) or not isinstance(after, dict):
                raise ConfigError("before and after must be effective Config objects")
            payload = config_diff(before, after)
        elif name == "onboard.config":
            onboarding_state = arguments.get("onboarding_state", "first-run")
            if onboarding_state not in ONBOARDING_STATES:
                raise ConfigError(f"unknown onboarding state {onboarding_state!r}")
            payload = config_onboarding_plan(
                mcp_path_list(arguments, "layer_paths"),
                mcp_fragments(arguments),
                requested_behavior=mcp_requested_behavior(arguments, "advisory"),
                plain_handoff_paths=mcp_path_list(arguments, "plain_handoff_paths"),
                shared_config_present=mcp_bool(arguments, "shared_config_present", True),
                onboarding_state=str(onboarding_state),
                revise_sections=mcp_string_list(arguments, "revise_sections"),
            )
        elif name == "migrate.config_preview":
            payload = migration_apply(
                mcp_raw_path_list(arguments, "layer_paths"),
                mcp_fragments(arguments),
                apply=False,
            )
        elif name == "migrate.config_apply":
            payload = migration_apply(
                mcp_raw_path_list(arguments, "layer_paths"),
                mcp_fragments(arguments),
                apply=True,
                apply_authority=mcp_apply_authority(arguments),
                allowed_root=allowed_root,
                forbidden_write_roots=forbidden_write_roots,
                expected_root_identity=expected_root_identity,
            )
        else:
            raise ConfigError(f"no dispatcher registered for MCP Config tool {name!r}")
    except (ConfigError, OSError, JSONDecodeError, UnicodeDecodeError) as exc:
        return mcp_error_result(tool, str(exc))
    return mcp_call_result(tool, payload)


def add_effective_config_arguments(parser: argparse.ArgumentParser, *, default_requested_behavior: str = "advisory") -> None:
    parser.add_argument("--layer", action="append", default=[])
    parser.add_argument("--plain-handoff", action="append", default=[])
    parser.add_argument(
        "--requested-behavior",
        choices=["advisory", "mutation"],
        default=default_requested_behavior,
        help="Behavior to evaluate for safety and readiness.",
    )
    add_schema_fragment_arguments(parser)


def add_onboarding_arguments(parser: argparse.ArgumentParser) -> None:
    add_effective_config_arguments(parser)
    parser.add_argument("--shared-config-missing", dest="shared_config_present", action="store_false", default=True)
    parser.add_argument("--onboarding-state", choices=sorted(ONBOARDING_STATES), default="first-run")
    parser.add_argument("--revise-section", action="append", default=[])


def add_allowed_root_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--allowed-root",
        help="Explicit operator-anchored directory containing eligible .toml write targets (defaults to current working directory).",
    )
    parser.add_argument(
        "--forbid-write-root",
        action="append",
        default=[],
        help="Repeatable directory path where local Config writes are forbidden (for example, an installed plugin root).",
    )


def add_migration_arguments(parser: argparse.ArgumentParser, *, include_apply_flag: bool) -> None:
    parser.add_argument("--layer", action="append", default=[])
    add_schema_fragment_arguments(parser)
    if include_apply_flag:
        parser.add_argument("--apply", action="store_true")
    parser.add_argument("--apply-authority", choices=["operator"])
    add_allowed_root_argument(parser)


def add_diff_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--before", required=True)
    parser.add_argument("--after", required=True)


def add_schema_fragment_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--issue-tracker-ops", action="store_true")
    parser.add_argument(
        "--schema-fragment",
        action="append",
        default=[],
        help="Explicit declarative schema fragment descriptor path (.json or .toml).",
    )


def cli_fragments(
    args: argparse.Namespace,
    *,
    required: bool,
    display_operation: str,
) -> list[SchemaFragment]:
    fragments: list[SchemaFragment] = []
    if args.issue_tracker_ops:
        fragments.append(issue_tracker_ops_fragment())
    for raw_path in getattr(args, "schema_fragment", []):
        fragments.append(load_schema_fragment(Path(raw_path)))
    fragments = validate_registered_fragments(fragments)
    if required and not fragments:
        raise ConfigError(
            f"{display_operation} requires at least one schema fragment flag (--issue-tracker-ops or --schema-fragment)"
        )
    return fragments


def add_authoring_change_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--set", action="append", default=[], dest="changes", help="Authoring change as namespace.field=value.")
    parser.add_argument("--rationale")


def add_authoring_plan_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--plan-authority", choices=["operator"])
    parser.add_argument(
        "--requested-behavior",
        choices=["advisory", "mutation"],
        default="mutation",
        help="Behavior to evaluate for virtual post-change Config safety and readiness.",
    )


def add_patch_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--layer", action="append", default=[])
    parser.add_argument("--source-target", required=True)
    add_schema_fragment_arguments(parser)
    add_authoring_change_arguments(parser)
    add_authoring_plan_arguments(parser)
    add_allowed_root_argument(parser)


def add_create_layer_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--layer", action="append", default=[])
    parser.add_argument("--destination", required=True)
    parser.add_argument("--layer-name", choices=LAYER_PRECEDENCE, required=True)
    parser.add_argument("--source-category", choices=sorted(SOURCE_CATEGORIES), required=True)
    add_schema_fragment_arguments(parser)
    add_authoring_change_arguments(parser)
    add_authoring_plan_arguments(parser)
    add_allowed_root_argument(parser)


def add_apply_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--plan", required=True, help="Reviewed authoring plan artifact JSON path, or '-' for stdin.")
    parser.add_argument("--layer", action="append", default=[])
    parser.add_argument("--apply-authority", choices=["operator"])
    add_schema_fragment_arguments(parser)
    add_allowed_root_argument(parser)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compute Agent Equipment Config v0 outputs.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    effective = subparsers.add_parser("effective-config")
    add_effective_config_arguments(effective)
    effective.set_defaults(operation="config_resolve", display_operation="effective-config")

    onboarding = subparsers.add_parser("onboarding-plan")
    add_onboarding_arguments(onboarding)
    onboarding.set_defaults(operation="onboard_config", display_operation="onboarding-plan")

    migration = subparsers.add_parser("migration-apply")
    add_migration_arguments(migration, include_apply_flag=True)
    migration.set_defaults(operation="migrate_config", display_operation="migration-apply")

    diff = subparsers.add_parser("config-diff")
    add_diff_arguments(diff)
    diff.set_defaults(operation="config_diff", display_operation="config-diff")

    create_layer = subparsers.add_parser("create-layer")
    add_create_layer_arguments(create_layer)
    create_layer.set_defaults(operation="create_layer", display_operation="create-layer")

    config = subparsers.add_parser("config")
    config_subparsers = config.add_subparsers(dest="config_operation", required=True)
    config_capabilities_parser = config_subparsers.add_parser("capabilities")
    config_capabilities_parser.set_defaults(
        operation="config_capabilities",
        display_operation="config capabilities",
    )
    config_resolve = config_subparsers.add_parser("resolve")
    add_effective_config_arguments(config_resolve)
    config_resolve.set_defaults(operation="config_resolve", display_operation="config resolve")
    config_validate = config_subparsers.add_parser("validate", formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    add_effective_config_arguments(config_validate, default_requested_behavior="mutation")
    config_validate.add_argument("--include-effective-config", action="store_true")
    config_validate.set_defaults(operation="config_validate", display_operation="config validate")
    config_diff = config_subparsers.add_parser("diff")
    add_diff_arguments(config_diff)
    config_diff.set_defaults(operation="config_diff", display_operation="config diff")
    config_propose = config_subparsers.add_parser("propose")
    add_schema_fragment_arguments(config_propose)
    add_authoring_change_arguments(config_propose)
    config_propose.set_defaults(operation="config_propose", display_operation="config propose")
    config_patch = config_subparsers.add_parser("patch")
    add_patch_arguments(config_patch)
    config_patch.set_defaults(operation="config_patch", display_operation="config patch")
    config_apply = config_subparsers.add_parser("apply")
    add_apply_arguments(config_apply)
    config_apply.set_defaults(operation="config_apply", display_operation="config apply")

    onboard = subparsers.add_parser("onboard")
    onboard_subparsers = onboard.add_subparsers(dest="onboard_operation", required=True)
    onboard_config = onboard_subparsers.add_parser("config")
    add_onboarding_arguments(onboard_config)
    onboard_config.set_defaults(operation="onboard_config", display_operation="onboard config")

    migrate = subparsers.add_parser("migrate")
    migrate_subparsers = migrate.add_subparsers(dest="migrate_operation", required=True)
    migrate_config = migrate_subparsers.add_parser("config")
    migrate_config_subparsers = migrate_config.add_subparsers(dest="migrate_config_operation", required=True)
    migrate_preview = migrate_config_subparsers.add_parser("preview")
    add_migration_arguments(migrate_preview, include_apply_flag=False)
    migrate_preview.set_defaults(operation="migrate_config", display_operation="migrate config preview", apply=False)
    migrate_apply = migrate_config_subparsers.add_parser("apply")
    add_migration_arguments(migrate_apply, include_apply_flag=False)
    migrate_apply.set_defaults(operation="migrate_config", display_operation="migrate config apply", apply=True)

    return parser


def run(
    argv: list[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    stdin: TextIO | None = None,
    stdout_text: bool = False,
) -> int | str:
    parser = build_parser()
    args = parser.parse_args(argv)
    output = stdout or sys.stdout
    error_output = stderr or sys.stderr
    try:
        operation = args.operation
        display_operation = args.display_operation
        raw_allowed_root = getattr(args, "allowed_root", None)
        if raw_allowed_root is not None:
            if not raw_allowed_root.strip():
                raise ConfigError("--allowed-root must be a non-empty directory path")
            allowed_root: Path | None = Path(raw_allowed_root)
        else:
            allowed_root = None
        raw_forbidden_roots = getattr(args, "forbid_write_root", [])
        forbidden_write_roots: list[Path] = []
        for raw_forbidden_root in raw_forbidden_roots:
            if not isinstance(raw_forbidden_root, str) or not raw_forbidden_root.strip():
                raise ConfigError("--forbid-write-root must be a non-empty directory path")
            forbidden_write_roots.append(Path(raw_forbidden_root))
        if operation == "config_capabilities":
            payload = config_capabilities()
        elif operation == "config_diff":
            before = json.loads(Path(args.before).read_text(encoding="utf-8"))
            after = json.loads(Path(args.after).read_text(encoding="utf-8"))
            payload = config_diff(before, after)
        elif operation == "config_propose":
            fragments = cli_fragments(args, required=True, display_operation=display_operation)
            payload = config_proposal(parse_authoring_changes(args.changes), fragments, rationale=args.rationale)
        elif operation == "config_patch":
            fragments = cli_fragments(args, required=True, display_operation=display_operation)
            payload = config_patch_plan(
                [Path(path) for path in args.layer],
                fragments,
                source_target=args.source_target,
                changes=parse_authoring_changes(args.changes),
                plan_authority=args.plan_authority,
                requested_behavior=args.requested_behavior,
                rationale=args.rationale,
                allowed_root=allowed_root,
                forbidden_write_roots=forbidden_write_roots,
            )
        elif operation == "create_layer":
            fragments = cli_fragments(args, required=True, display_operation=display_operation)
            payload = create_layer_plan(
                [Path(path) for path in args.layer],
                fragments,
                destination=args.destination,
                layer_name=args.layer_name,
                source_category=args.source_category,
                changes=parse_authoring_changes(args.changes),
                plan_authority=args.plan_authority,
                requested_behavior=args.requested_behavior,
                rationale=args.rationale,
                allowed_root=allowed_root,
                forbidden_write_roots=forbidden_write_roots,
            )
        elif operation == "config_apply":
            plan = read_authoring_plan(args.plan, stdin=stdin)
            fragments = cli_fragments(args, required=False, display_operation=display_operation)
            payload = config_apply_plan(
                plan,
                [Path(path) for path in args.layer],
                fragments,
                apply_authority=args.apply_authority,
                allowed_root=allowed_root,
                forbidden_write_roots=forbidden_write_roots,
            )
        else:
            fragments = cli_fragments(args, required=True, display_operation=display_operation)
            if operation == "onboard_config":
                payload = config_onboarding_plan(
                    [Path(path) for path in args.layer],
                    fragments,
                    requested_behavior=args.requested_behavior,
                    plain_handoff_paths=[Path(path) for path in args.plain_handoff],
                    shared_config_present=args.shared_config_present,
                    onboarding_state=args.onboarding_state,
                    revise_sections=args.revise_section,
                )
            elif operation == "migrate_config":
                payload = migration_apply(
                    list(args.layer),
                    fragments,
                    apply=args.apply,
                    apply_authority=args.apply_authority,
                    allowed_root=allowed_root,
                    forbidden_write_roots=forbidden_write_roots,
                )
            elif operation == "config_validate":
                payload = config_validation_report(
                    [Path(path) for path in args.layer],
                    fragments,
                    requested_behavior=args.requested_behavior,
                    plain_handoff_paths=[Path(path) for path in args.plain_handoff],
                    include_effective_config=args.include_effective_config,
                )
            else:
                payload = effective_config(
                    [Path(path) for path in args.layer],
                    fragments,
                    requested_behavior=args.requested_behavior,
                    plain_handoff_paths=[Path(path) for path in args.plain_handoff],
                )
    except (ConfigError, OSError, JSONDecodeError, UnicodeDecodeError) as exc:
        if stdout_text:
            raise
        error_output.write(f"error: {exc}\n")
        return 2
    text = json.dumps(redact_for_cli(payload), indent=2, sort_keys=True) + "\n"
    if stdout_text:
        return text
    # CLI output is redacted by redact_for_cli before this write boundary.
    output.writelines([text])
    if operation in {"config_propose", "config_patch", "create_layer"} and payload.get("refusal_codes"):
        return 1
    if operation == "config_apply" and not payload.get("applied"):
        return 1
    if operation == "config_validate" and not payload["passed"]:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    result = run(argv)
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    raise SystemExit(main())
