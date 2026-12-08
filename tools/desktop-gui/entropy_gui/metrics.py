"""Bounded parsing helpers for entropy-server Prometheus exposition."""

import json
import math
import re
from types import MappingProxyType


MAX_METRICS_BYTES = 128 * 1024
MAX_METRICS_LINES = 1024
MAX_METRICS_SERIES = 96
MAX_METRIC_LABELS = 16
MAX_METRIC_LINE_BYTES = 4096

_NAME = re.compile(r"[A-Za-z_:][A-Za-z0-9_:]*")
_LABEL_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TYPES = frozenset(("counter", "gauge", "histogram", "summary", "untyped", "info", "stateset"))


class MetricsError(ValueError):
    """The response is not a safe, bounded Prometheus text exposition."""


def _quoted(text, position):
    if position >= len(text) or text[position] != '"':
        raise MetricsError("Metric label value is not quoted")
    start = position
    position += 1
    escaped = False
    while position < len(text):
        character = text[position]
        position += 1
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == '"':
            try:
                value = json.loads(text[start:position])
            except (TypeError, ValueError) as error:
                raise MetricsError("Metric label contains an invalid escape") from error
            if not isinstance(value, str) or len(value) > 256:
                raise MetricsError("Metric label value is too long")
            if any(ord(character) < 32 or ord(character) == 127 for character in value):
                raise MetricsError("Metric label value contains a control character")
            return value, position
    raise MetricsError("Metric label value is unterminated")


def _labels(text):
    values = {}
    position = 0
    while position < len(text):
        while position < len(text) and text[position].isspace():
            position += 1
        match = _LABEL_NAME.match(text, position)
        if not match:
            raise MetricsError("Metric label name is invalid")
        name = match.group(0)
        if len(name) > 128 or name in values:
            raise MetricsError("Metric label name is duplicate or too long")
        position = match.end()
        while position < len(text) and text[position].isspace():
            position += 1
        if position >= len(text) or text[position] != "=":
            raise MetricsError("Metric label is missing '='")
        position += 1
        while position < len(text) and text[position].isspace():
            position += 1
        value, position = _quoted(text, position)
        values[name] = value
        if len(values) > MAX_METRIC_LABELS:
            raise MetricsError("Metric series has too many labels")
        while position < len(text) and text[position].isspace():
            position += 1
        if position == len(text):
            break
        if text[position] != ",":
            raise MetricsError("Metric labels are not comma separated")
        position += 1
        if position == len(text):
            raise MetricsError("Metric labels end with a comma")
    return tuple(sorted(values.items()))


def _sample(line):
    match = _NAME.match(line)
    if not match:
        raise MetricsError("Metric sample name is invalid")
    name = match.group(0)
    if len(name) > 128:
        raise MetricsError("Metric sample name is too long")
    position = match.end()
    labels = ()
    if position < len(line) and line[position] == "{":
        start = position + 1
        position = start
        quoted = False
        escaped = False
        while position < len(line):
            character = line[position]
            if escaped:
                escaped = False
            elif quoted and character == "\\":
                escaped = True
            elif character == '"':
                quoted = not quoted
            elif character == "}" and not quoted:
                break
            position += 1
        if position >= len(line) or line[position] != "}":
            raise MetricsError("Metric label set is unterminated")
        labels = _labels(line[start:position]) if position != start else ()
        position += 1
    if position >= len(line) or not line[position].isspace():
        raise MetricsError("Metric sample is missing its value")
    fields = line[position:].split()
    if len(fields) not in (1, 2):
        raise MetricsError("Metric sample has unexpected fields")
    if any(len(field) > 128 for field in fields):
        raise MetricsError("Metric sample value is too long")
    try:
        value = float(fields[0])
        if len(fields) == 2:
            float(fields[1])  # Accept, but do not trust or render, an optional timestamp.
    except ValueError as error:
        raise MetricsError("Metric sample value is invalid") from error
    if not math.isfinite(value):
        raise MetricsError("Metric sample value is not finite")
    return name, labels, fields[0], value


def _identifier(name, labels):
    if not labels:
        return name
    rendered = ",".join(f"{key}={json.dumps(value, ensure_ascii=False)}" for key, value in labels)
    return f"{name}{{{rendered}}}"


def parse_metrics(data):
    """Parse a bounded Prometheus 0.0.4 response into display-safe series.

    The entropy-server endpoint currently emits counters, gauges and fixed
    labels. Keeping this parser deliberately strict avoids turning the desktop
    monitor into a general-purpose, high-cardinality Prometheus client.
    """
    if not isinstance(data, bytes) or len(data) > MAX_METRICS_BYTES:
        raise MetricsError("Metrics response exceeds 128 KiB")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise MetricsError("Metrics response is not UTF-8") from error
    lines = text.splitlines()
    if len(lines) > MAX_METRICS_LINES:
        raise MetricsError("Metrics response has too many lines")

    helps = {}
    kinds = {}
    samples = []
    identifiers = set()
    for raw in lines:
        if len(raw.encode("utf-8")) > MAX_METRIC_LINE_BYTES:
            raise MetricsError("Metrics response contains an oversized line")
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            if line.startswith("# HELP "):
                parts = line.split(" ", 3)
                if len(parts) != 4 or not _NAME.fullmatch(parts[2]) or len(parts[2]) > 128 or len(parts[3]) > 1024:
                    raise MetricsError("Metric HELP declaration is invalid")
                if parts[2] in helps:
                    raise MetricsError("Metric HELP declaration is duplicate")
                helps[parts[2]] = parts[3]
            elif line.startswith("# TYPE "):
                parts = line.split()
                if len(parts) != 4 or not _NAME.fullmatch(parts[2]) or parts[3] not in _TYPES:
                    raise MetricsError("Metric TYPE declaration is invalid")
                if parts[2] in kinds:
                    raise MetricsError("Metric TYPE declaration is duplicate")
                kinds[parts[2]] = parts[3]
            elif line != "# EOF" and not line.startswith("# UNIT "):
                # Ordinary Prometheus comments are safe to ignore.
                continue
            continue
        name, labels, raw_value, value = _sample(line)
        identifier = _identifier(name, labels)
        if identifier in identifiers:
            raise MetricsError("Metric series is duplicate")
        identifiers.add(identifier)
        samples.append((identifier, name, labels, raw_value, value))
        if len(samples) > MAX_METRICS_SERIES:
            raise MetricsError("Metrics response has too many series")

    if not samples:
        raise MetricsError("Metrics response contains no samples")
    return tuple(MappingProxyType({
        "id": identifier,
        "name": name,
        "labels": labels,
        "raw": raw_value,
        "value": value,
        "type": kinds.get(name, "untyped"),
        "help": helps.get(name, ""),
    }) for identifier, name, labels, raw_value, value in samples)
