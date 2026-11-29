"""JSON Schema validation with a dependency-free fallback.

优先使用 jsonschema 库；未安装时退回到内置的 draft-2020-12 子集校验器。
内建校验器只支持本仓库 schemas/ 实际用到的关键字，够用但不完备——
`chaos validate` 会打印当前使用的是哪一条路径。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import FRAMEWORK_HOME
from .util import ChaosError

try:  # pragma: no cover - 取决于环境
    import jsonschema as _jsonschema
    from jsonschema import Draft202012Validator as _Validator
except Exception:  # pragma: no cover
    _jsonschema = None
    _Validator = None


BACKEND = "jsonschema" if _Validator is not None else "builtin"


def schema_dir() -> Path:
    override = __import__("os").environ.get("CHAOS_FLOW_HOME")
    base = Path(override) if override else FRAMEWORK_HOME
    path = base / "schemas"
    if not path.is_dir():
        raise ChaosError(f"找不到 schemas 目录：{path}（可用 CHAOS_FLOW_HOME 指定）")
    return path


def load_schema(name: str) -> dict:
    path = schema_dir() / f"{name}.schema.json"
    if not path.exists():
        raise ChaosError(f"未知 schema：{name}（{path} 不存在）")
    return json.loads(path.read_text(encoding="utf-8"))


def validate(instance: Any, schema_name_or_dict: str | dict, *, label: str = "") -> list[str]:
    schema = load_schema(schema_name_or_dict) if isinstance(schema_name_or_dict, str) else schema_name_or_dict
    if _Validator is not None:
        errors = sorted(_Validator(schema).iter_errors(instance), key=lambda e: list(e.path))
        out = []
        for err in errors:
            where = "/".join(str(p) for p in err.path) or "<root>"
            out.append(f"{where}: {err.message}")
        return out
    return _BuiltinValidator(schema).errors(instance, path="")


_TYPE_MAP: dict[str, type | tuple[type, ...]] = {
    "object": dict,
    "array": list,
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "null": type(None),
}


def _check_type(value: Any, expected: Any) -> bool:
    names = expected if isinstance(expected, list) else [expected]
    for name in names:
        py = _TYPE_MAP.get(name)
        if py is None:
            continue
        if name in ("number", "integer") and isinstance(value, bool):
            continue
        if isinstance(value, py):
            return True
    return False


class _BuiltinValidator:
    def __init__(self, schema: dict):
        self.schema = schema

    def errors(self, value: Any, path: str = "") -> list[str]:
        return self._walk(value, self.schema, path)

    def _walk(self, value: Any, schema: dict, path: str) -> list[str]:
        out: list[str] = []
        where = path or "<root>"

        if "type" in schema and not _check_type(value, schema["type"]):
            out.append(f"{where}: 类型应为 {schema['type']}，实际 {type(value).__name__}")
            return out

        if "enum" in schema and value not in schema["enum"]:
            out.append(f"{where}: 取值 {value!r} 不在 {schema['enum']} 之内")

        if isinstance(value, str):
            if "minLength" in schema and len(value) < schema["minLength"]:
                out.append(f"{where}: 长度应 >= {schema['minLength']}")
            if "maxLength" in schema and len(value) > schema["maxLength"]:
                out.append(f"{where}: 长度应 <= {schema['maxLength']}")
            if "pattern" in schema and not re.search(schema["pattern"], value):
                out.append(f"{where}: 不匹配模式 {schema['pattern']}")

        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in schema and value < schema["minimum"]:
                out.append(f"{where}: 应 >= {schema['minimum']}")
            if "maximum" in schema and value > schema["maximum"]:
                out.append(f"{where}: 应 <= {schema['maximum']}")

        if isinstance(value, dict):
            for key in schema.get("required", []):
                if key not in value:
                    out.append(f"{where}: 缺少必填字段 {key}")
            props = schema.get("properties", {})
            for key, sub in value.items():
                child = f"{path}/{key}" if path else key
                if key in props:
                    out.extend(self._walk(sub, props[key], child))
                else:
                    addl = schema.get("additionalProperties", True)
                    if addl is False:
                        out.append(f"{where}: 不允许额外字段 {key}")
                    elif isinstance(addl, dict):
                        out.extend(self._walk(sub, addl, child))

        if isinstance(value, list) and "items" in schema and isinstance(schema["items"], dict):
            for idx, item in enumerate(value):
                out.extend(self._walk(item, schema["items"], f"{path}/{idx}" if path else str(idx)))

        return out
