"""agy canonical model policy and process-shared availability (#830)."""
from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MODEL = "gemini-4-neon-medium"
CATALOG_TTL = 300
COOLDOWN_SECONDS = 600
# `#1523` — 긴 대기 중에도 이 간격마다 실제 작업 호출 하나를 통과시켜 한도가 일찍 풀렸는지 본다.
#    2026-12-25 「Resets in 62h1m17s」 를 저장한 뒤 한도가 먼저 풀렸는데 하루 넘게 부르지 않았다.
PROBE_SECONDS = 3600
_PARSER_LOCK = threading.Lock()


def usage_parser():
    """Use the canonical parser, also for the existing bare layer2_verify entry."""
    try:
        from master.work import usage
        return usage
    except ModuleNotFoundError as exc:
        if exc.name not in ("master", "master.work", "master.work.usage"):
            raise
    # The standalone script puts master/, rather than its parent, on sys.path.
    # Load that same verified parser file without importing work/__init__.py.
    name = "_ax_agy_usage_parser"
    with _PARSER_LOCK:
        if name in sys.modules:
            return sys.modules[name]
        spec = importlib.util.spec_from_file_location(name, Path(__file__).parent / "work" / "usage.py")
        if spec is None or spec.loader is None:
            raise ImportError("cannot load existing agy usage parser")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(name, None)
            raise
        return module


@dataclass
class AgyResult:
    raw: str | None = None
    rc: int = -1
    why: str = ""
    requested_model: str = ""
    actual_model: str = ""
    model_source: str = ""
    attempts: list = field(default_factory=list)
    # `#1021` — 대화 id(`~/.gemini/antigravity-cli/conversations/<id>.db` = 수집 사본 `brain/<id>`).
    #    `layer2_verify.run_agy` 가 호출 뒤 BRIEF 표지로 찾는다. 못 찾으면 빈 값.
    conversation_id: str = ""


def default_state_path() -> Path:
    override = os.environ.get("AX_AGY_STATE_PATH")
    if override:
        return Path(override)
    root = os.environ.get("AX_PROJECTS_ROOT")
    if root:
        return Path(root) / ".ax" / "agy" / "models.json"
    return Path.home() / ".cache" / "ax-agy" / "models.json"


@contextmanager
def _state(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(data, dict):
            raise ValueError("agy model state must be an object")
        yield data
        fd, name = tempfile.mkstemp(prefix=".models-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(data, out, ensure_ascii=False)
                out.flush()
                os.fsync(out.fileno())
            os.replace(name, path)
        finally:
            if os.path.exists(name):
                os.unlink(name)


def _catalog_run(exe: str, timeout: float) -> str:
    proc = subprocess.run([exe, "models"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout,
                          stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise RuntimeError(f"agy models rc={proc.returncode}: {(proc.stderr or proc.stdout).strip()}")
    return proc.stdout


def reset_deadline(text: str, now: float) -> float:
    """Relative quota reset durations; absent/unknown resets use a bounded cooldown."""
    match = re.search(r"resets?\s+in\s*[:=]?\s*~?\s*((?:\d+(?:\.\d+)?\s*(?:hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s|days?|d)\s*)+)",
                      text, re.I)
    seconds = 0.0
    if match:
        for number, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]+)", match.group(1), re.I):
            factor = {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit[0].lower()]
            seconds += float(number) * factor
    return now + (seconds if seconds > 0 else COOLDOWN_SECONDS)


# 🔴 `#845` — 한도 신호만 잡는다. 종전 `\b429\b|…|quota|…` 는 agy CLI 정상 로그(`quota_manager.go`
#    · `doRefreshQuota` · `quotaProject=`)와 glog 스레드 번호 열(`… 429 cache.go`)에 걸려, 실측 로그
#    248개 중 247개가 「한도」였다 — 타임아웃이든 빈 출력이든 실패마다 600초 쿨다운이 걸렸다.
#    실제 소진(2026-10-18): `RESOURCE_EXHAUSTED (code 429): Individual quota reached. … Resets in 150h53m7s.`
_LIMIT_RE = re.compile(
    r"RESOURCE_EXHAUSTED|\b(?:code|status|http)[\s:=]*429\b|\b429\s+too many requests"
    r"|quota\s+(?:reached|exceeded|exhausted)|rate[\s_-]?limit(?:ed|\s+exceeded|\s+reached)"
    r"|too many requests", re.I)


def _limited(text: str) -> bool:
    return bool(_LIMIT_RE.search(text))


def _log(msg: str) -> None:
    print(f"[agy] {msg}", file=sys.stderr, flush=True)


def _cooldown_gate(data: dict, model: str, now: float) -> str:
    """대기 중이면 건너뛸 사유, 불러도 되면 빈 문자열 (`#1523`).

    확인할 때가 됐으면 다음 확인 시각을 먼저 미루고 통과시킨다. `_state` 잠금 안에서 불러야 동시에 하나만 나간다.
    확인 시각이 없는 긴 대기는 `#1523` 전 기록이라 바로 확인한다. 짧은 대기는 초기화 시각까지 기다린다.
    """
    until = float(data.setdefault("cooldowns", {}).get(model, 0))
    left = until - now
    if left <= 0:
        return ""
    probes = data.setdefault("probes", {})
    due = float(probes.get(model, now if left > PROBE_SECONDS else until))
    if due > now:
        note = f" · 다음 확인 {due - now:.0f}s 뒤" if due < until else ""
        return f"{model}: model cooldown {left:.0f}s{note}"
    probes[model] = now + PROBE_SECONDS
    _log(f"{model} 한도 확인 호출 — 대기 {left:.0f}s 남음, 이번 작업으로 풀렸는지 본다")
    return ""


def _set_cooldown(data: dict, model: str, until: float, now: float) -> None:
    """한도 대기를 적는다. 확인 시각은 대기가 확인 간격보다 길 때만 둔다 (`#1523`)."""
    data.setdefault("cooldowns", {})[model] = until
    probes = data.setdefault("probes", {})
    if until - now > PROBE_SECONDS:
        probes[model] = now + PROBE_SECONDS
    else:
        probes.pop(model, None)


def _clear_cooldown(data: dict, model: str, now: float) -> None:
    """성공한 모델의 대기와 확인 시각을 지운다. 일찍 풀렸으면 로그를 남긴다 (`#1523`)."""
    until = data.setdefault("cooldowns", {}).pop(model, None)
    data.setdefault("probes", {}).pop(model, None)
    if until is not None and float(until) > now:
        _log(f"{model} 대기 해제 — 응답을 받았다(저장된 초기화보다 {float(until) - now:.0f}s 일찍)")


def execute(exe, build_command, runner, *, timeout, model="",
            fallback_models=(), state_path=None, catalog_runner=None,
            clock=time.time) -> AgyResult:
    """Run explicit models; runner returns `(output, why, rc, raw_stdout)`."""
    result = AgyResult()
    path = Path(state_path) if state_path is not None else default_state_path()
    deadline = time.monotonic() + timeout
    try:
        models = tuple(dict.fromkeys((model or DEFAULT_MODEL, *fallback_models)))
        usage = usage_parser()
        # Policy is checked before metadata or generation, including labels and aliases.
        for selected in models:
            if not usage.is_neon_model_id(selected):
                raise ValueError(f"canonical Neon model id required: {selected!r}")
        now = clock()
        with _state(path) as data:
            cached = data.get("catalog", {})
            valid_cache = (cached.get("exe") == exe and
                           0 <= now - float(cached.get("at", 0)) < CATALOG_TTL and
                           isinstance(cached.get("models"), dict) and cached["models"])
            if valid_cache:
                catalog = cached["models"]
            else:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("agy deadline before model catalog")
                catalog = usage.parse_agy_catalog((catalog_runner or _catalog_run)(exe, remaining))
                data["catalog"] = {"exe": exe, "at": now, "models": catalog}
            for selected in models:
                if selected not in catalog:
                    raise ValueError(f"model absent from agy models (aliases rejected): {selected}")
                label = usage.agy_model_id(str(catalog[selected]))
                # #1320 — 1.6.1 표시명은 세대 번호가 없다. 계열·등급이 요청과 같을 때만 통과.
                if not usage.neon_label_matches(selected, label):
                    raise ValueError(f"model resolves to a non-Neon catalog label: {selected}")
        for selected in models:
            result.requested_model = selected
            with _state(path) as data:
                skip = _cooldown_gate(data, selected, clock())
            if skip:
                result.why = skip
                result.attempts.append({"requested_model": selected, "skipped": result.why})
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                result.why = "agy total timeout"
                break
            with tempfile.TemporaryDirectory(prefix="ax-agy-model-") as td:
                log_path = Path(td) / "attempt.log"
                started = time.monotonic()
                out, why, rc, raw = runner(build_command(selected, str(log_path)),
                                           timeout=remaining)
                elapsed = time.monotonic() - started
                log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
            trace = usage.parse_agy_log(log)
            parsed = usage.parse_agy_json(raw or out or "")
            actual = trace["model"] or (parsed[3] if parsed else "")
            if actual and actual != selected and usage.neon_label_matches(selected, actual):
                actual = selected               # #1320 — 세대 없는 표시명을 정본 id 로 적는다
            source = trace.get("model_source", "log") if trace["model"] else ("envelope" if actual else "")
            error = usage.agy_envelope_error(raw or out or "")
            evidence = "\n".join((why or "", error, log))
            failure = why or trace["final_failure"]
            if parsed is not None and not parsed[0].strip():
                failure = failure or "빈 출력 (rc=0)" + (f" status={parsed[2]}" if parsed[2] != "SUCCESS" else "")
            mismatch = bool(actual and actual != selected)
            if mismatch:
                failure = f"agy model mismatch: requested={selected}, actual={actual}; output rejected"
            elif parsed and parsed[2] == "ERROR" and not trace["recovered"]:
                failure = failure or error or "agy status=ERROR without proven recovery"
            if out is None:
                failure = failure or f"agy failed rc={rc}"
            # 사용자 결정(#830): 실제 모델을 증명하지 못한 출력은 쓰지 않는다. 별칭이 조용히
            # 다른 모델로 풀린 사고가 바로 이 「미상」 상태였다. 쿨다운·폴백 없이 실패로 닫는다.
            unknown = not failure and not actual
            if unknown:
                failure = f"agy 실제 모델 미상 — 출력 사용 금지 (requested={selected})"
            result.raw, result.rc, result.why = (None if unknown else raw or out), rc, failure
            result.actual_model, result.model_source = actual, source
            result.attempts.append({"requested_model": selected, "actual_model": actual,
                                    "model_source": source, "raw": raw or out,
                                    "rc": rc, "why": failure, "seconds": elapsed})
            with _state(path) as data:
                if (failure and not mismatch and not unknown and _limited(evidence)
                        and not trace["recovered"]):
                    now = clock()
                    _set_cooldown(data, selected, reset_deadline(evidence, now), now)
                elif not failure:
                    _clear_cooldown(data, selected, clock())
            if not failure:
                return result
            # Unknown failures, unknown models and alias mismatches are not hidden by model fallback.
            if mismatch or unknown or not (_limited(evidence) and not trace["recovered"]):
                break
    except (OSError, ValueError, TypeError, RuntimeError, TimeoutError,
            subprocess.SubprocessError) as exc:
        result.why = f"agy model policy: {type(exc).__name__}: {exc}"
    return result
