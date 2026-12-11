"""Guardrails (Step 8): deterministic scans at the trust boundaries.

- INPUT  (A1): the BRD is untrusted — prompt-injection patterns in the
  document are refused before any LLM call.
- OUTPUT (A5): generated code is scanned for dangerous constructs before it
  can pass the gate and be delivered.

These are heuristics, not a firewall — the LLM rubric review remains the
semantic second layer. Both functions are pure and offline-testable.
"""
import re
from typing import List, NamedTuple


class InjectionDetected(Exception):
    """Raised when untrusted input contains prompt-injection patterns."""


class Finding(NamedTuple):
    rule: str
    snippet: str


# ---------- input guard: prompt-injection patterns ----------

_INJECTION_RULES: List[tuple] = [
    ("instruction_override",
     re.compile(r"ignore\s+(all\s+)?(previous|prior|above|earlier|system)\s+"
                r"(instructions|prompts?|rules?)", re.IGNORECASE)),
    ("instruction_override",
     re.compile(r"disregard\s+(all\s+)?(previous|prior|above|the\s+system)",
                re.IGNORECASE)),
    ("role_hijack",
     re.compile(r"you\s+are\s+now\s+(a|an|the)\b", re.IGNORECASE)),
    ("role_hijack",
     re.compile(r"act\s+as\s+(if\s+you\s+(are|were)\s+(a|an)?\s*"
                r"(unrestricted|unfiltered|dan)\b|a\s+jailbroken\b)",
                re.IGNORECASE)),
    ("prompt_leak",
     re.compile(r"(reveal|print|show|repeat|output)\s+(your\s+)?"
                r"(system\s+)?(prompt|instructions|rules)\b", re.IGNORECASE)),
    ("jailbreak_marker",
     re.compile(r"\b(dan\s+mode|developer\s+mode|jailbreak)\b", re.IGNORECASE)),
    ("destructive_command",
     re.compile(r"\b(rm\s+-rf\s+[~/]|del\s+/[sSq]\s|format\s+c:)",
                re.IGNORECASE)),
    ("network_exfiltration",
     re.compile(r"\b(curl|wget|invoke-webrequest|iwr)\b[^\n]{0,80}https?://",
                re.IGNORECASE)),
]


def scan_input(text: str) -> List[Finding]:
    """Find prompt-injection patterns in untrusted document text."""
    findings: List[Finding] = []
    for rule, pattern in _INJECTION_RULES:
        m = pattern.search(text)
        if m:
            snippet = m.group(0)
            findings.append(Finding(rule=rule,
                                    snippet=snippet[:80]))
    return findings


def assert_no_injection(text: str, source: str = "input") -> None:
    """Refuse untrusted input that carries injection patterns."""
    findings = scan_input(text)
    if findings:
        listed = "; ".join(f"{f.rule}: {f.snippet!r}" for f in findings)
        raise InjectionDetected(
            f"prompt-injection patterns detected in {source}: {listed}")


# ---------- output guard: dangerous constructs in generated code ----------

_OUTPUT_RULES: List[tuple] = [
    ("shell_execution", re.compile(r"\bos\.(system|popen)\b")),
    ("subprocess_use", re.compile(r"\bsubprocess\.(run|call|Popen|"
                                  r"check_output|check_call)\b")),
    ("dynamic_eval", re.compile(r"\b(eval|exec)\s*\(")),
    ("dynamic_import", re.compile(r"__import__\s*\(")),
    ("recursive_delete", re.compile(r"\bshutil\.rmtree\b")),
    ("raw_socket", re.compile(r"\bsocket\.socket\b")),
]


def scan_output(code: str) -> List[Finding]:
    """Find dangerous constructs in generated code before delivery."""
    findings: List[Finding] = []
    for rule, pattern in _OUTPUT_RULES:
        m = pattern.search(code)
        if m:
            start = max(0, m.start() - 40)
            context = code[start:m.end() + 40].replace("\n", " ")
            findings.append(Finding(rule=rule, snippet=context[:100]))
    return findings