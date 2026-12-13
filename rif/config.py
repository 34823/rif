"""Threshold/path resolution: CLI flag > env var > project TOML > default."""
from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib  # type: ignore

DEFAULT_FILE_THRESHOLD = 120
DEFAULT_SECTION_THRESHOLD = 40


class InstructionCharsError(ValueError):
    pass


@dataclass
class Config:
    file_threshold: int = DEFAULT_FILE_THRESHOLD
    section_threshold: int = DEFAULT_SECTION_THRESHOLD
    strict: bool = False
    claude_md_threshold: int | None = None  # overrides the line limit for AGENTS.md / CLAUDE.md
    exempt_sections: tuple[str, ...] = ()  # `## ` headings never flagged as too long
    instruction_chars: int | None = None


def load_toml(read_text: Callable[[str], str]) -> dict:
    for table in ("rif", "cimble"):
        try:
            text = read_text(f"{table}.toml")
        except FileNotFoundError:
            continue
        config = tomllib.loads(text).get(table, {})
        if not isinstance(config, dict):
            raise ValueError(f"invalid [{table}] configuration")
        return config
    return {}


def _env_bool(value: str) -> bool:
    return value.strip().lower() not in ("", "0", "false", "no")


def instruction_char_threshold() -> int | None:
    value = os.environ.get("RIF_INSTRUCTION_CHARS")
    if value is None:
        return None
    try:
        threshold = int(value)
    except ValueError:
        threshold = 0
    if threshold <= 0:
        raise InstructionCharsError("RIF_INSTRUCTION_CHARS must be a positive integer")
    return threshold


def resolve_config(
    root: Path,
    cli_file_threshold: int | None = None,
    cli_section_threshold: int | None = None,
    cli_strict: bool | None = None,
    *,
    toml_data: dict | None = None,
) -> Config:
    if toml_data is None:
        toml_data = load_toml(lambda name: (Path(root) / name).read_bytes().decode("utf-8"))

    if cli_file_threshold is not None:
        file_threshold = cli_file_threshold
    elif "RIF_FILE_THRESHOLD" in os.environ:
        file_threshold = int(os.environ["RIF_FILE_THRESHOLD"])
    else:
        file_threshold = int(toml_data.get("file_threshold", DEFAULT_FILE_THRESHOLD))

    if cli_section_threshold is not None:
        section_threshold = cli_section_threshold
    elif "RIF_SECTION_THRESHOLD" in os.environ:
        section_threshold = int(os.environ["RIF_SECTION_THRESHOLD"])
    else:
        section_threshold = int(toml_data.get("section_threshold", DEFAULT_SECTION_THRESHOLD))

    if cli_strict:
        strict = True
    elif "RIF_STRICT" in os.environ:
        strict = _env_bool(os.environ["RIF_STRICT"])
    else:
        strict = bool(toml_data.get("strict", False))

    return Config(
        file_threshold=file_threshold,
        section_threshold=section_threshold,
        strict=strict,
        claude_md_threshold=(
            int(toml_data["claude_md_threshold"]) if "claude_md_threshold" in toml_data else None
        ),
        exempt_sections=tuple(toml_data.get("exempt_sections", ())),
        instruction_chars=instruction_char_threshold(),
    )
