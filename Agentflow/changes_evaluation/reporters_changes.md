# Modified File: `reporters/console.py`

## Purpose

`console.py` provides `ConsoleReporter` — a class that pretty-prints evaluation reports to a terminal using ANSI color codes. It also exposes the `print_report()` convenience function used throughout the evaluation pipeline.

---

## What Changed

### Problem with the Old Code: Global State Mutation

The old `ConsoleReporter` had a critical design flaw: disabling colors was implemented by **mutating class-level attributes**:

```python
# OLD — Colors.disable() mutated global state
@classmethod
def disable(cls) -> None:
    cls.RESET = ""
    cls.BOLD = ""
    cls.RED = ""
    # ... etc

class ConsoleReporter:
    def __init__(self, use_color: bool = True, ...):
        if not use_color:
            Colors.disable()  # ← mutates class-level strings, affects ALL instances
```

**The bug:** If you created one reporter with `use_color=False`, it permanently disabled colors for every subsequent `ConsoleReporter` instance in the same process, even if they passed `use_color=True`. In test suites that created multiple reporters, the first `use_color=False` reporter would corrupt all subsequent output.

---

### The Fix: Per-Instance Color Holder (`_C` class)

```python
# ------- NEW APPROACH -------

# 1. A module-level const dict (never mutated)
_ANSI = {
    "RESET":    "\033[0m",
    "BOLD":     "\033[1m",
    "RED":      "\033[31m",
    # ...
}
_NO_COLOR = {k: "" for k in _ANSI}

# 2. A private per-instance color holder using __slots__
class _C:
    __slots__ = tuple(_ANSI.keys())

    def __init__(self, use_color: bool) -> None:
        source = _ANSI if use_color else _NO_COLOR
        for k, v in source.items():
            setattr(self, k, v)

# 3. Reporter creates its own _C instance
class ConsoleReporter:
    def __init__(self, use_color: bool = True, ...):
        self._c = _C(use_color)  # completely isolated — never affects other instances
```

**Line-level explanation:**

- `_ANSI` is a **plain dict constant** that never changes. It is the source of truth for ANSI codes.
- `_NO_COLOR` is a pre-built dict of empty strings for the same keys — no computation at runtime.
- `_C.__slots__` restricts the class to exactly the color key attributes. This prevents accidental attribute addition and provides a small memory/access speedup.
- `_C.__init__` copies from either `_ANSI` or `_NO_COLOR` based on `use_color`. After construction, each `ConsoleReporter` has its own `_c` object and modifying one has **zero effect** on others.

---

### How Reporters Now Use Colors

Every private method that produces colored output now begins with `c = self._c` and uses `c.RED`, `c.BOLD` etc. instead of `Colors.RED`, `Colors.BOLD`:

```python
# Before
def _print_header(self, report):
    self._print(f"{Colors.BOLD}{Colors.CYAN}╔{'═' * 60}╗{Colors.RESET}")

# After
def _print_header(self, report):
    c = self._c
    self._print(f"{c.BOLD}{c.CYAN}╔{'═' * 60}╗{c.RESET}")
```

This is purely mechanical — the same ANSI strings, just accessed through the instance-scoped `_c` instead of the class-scoped `Colors`.

---

### Deprecation Notice on `Colors.disable()`

The `Colors` class is retained for **backwards compatibility** (users may call `Colors.disable()` in existing code), but the method is now documented as deprecated:

```python
@classmethod
def disable(cls) -> None:
    """Disable colors globally on the Colors class.

    .. deprecated::
        Prefer ``ConsoleReporter(use_color=False)`` which scopes the
        change to a single instance and does not affect other reporters.
    """
```

---

### New Feature: `cr.reason` in Verbose Output

```python
# After (new lines in _print_case)
if cr.reason:
    self._print(f"        {c.DIM}Reason: {cr.reason}{c.RESET}")
```

`CriterionResult.reason` (added in `eval_result.py`) surfaces the `details["reason"]` field. When an LLM judge scores a response, the reasoning text is now shown in verbose output, making it much easier to understand *why* a case failed.

---

### `print_report()` Simplification

```python
# Before
def print_report(report, verbose=False, use_color=True):
    reporter = ConsoleReporter(use_color=use_color, verbose=verbose)
    reporter.report(report)

# After
def print_report(report, verbose=False, use_color=True):
    ConsoleReporter(use_color=use_color, verbose=verbose).report(report)
```

The temporary variable `reporter` is eliminated. The instance is created and immediately used without assignment — cleaner and semantically the same.

---

### Minor: Threshold Constants Hoisted

```python
# Before — defined inside the loop on every iteration
for criterion, stats in report.summary.criterion_stats.items():
    HIGH_PASS_RATE = 0.9    # ← re-created every loop iteration
    MED_PASS_RATE = 0.5

# After — defined once before the loop
HIGH_PASS_RATE = 0.9
MED_PASS_RATE  = 0.5
for criterion, stats in ...
```

A minor correctness/performance fix — Python constants in a loop are syntactically valid but semantically wasteful and misleading.

---

## Summary of Changes

| Change | Type | Impact |
|---|---|---|
| Per-instance `_C` color holder | Bug fix | Eliminates global state mutation |
| `Colors.disable()` deprecated | Deprecation | Guides users to correct pattern |
| `c = self._c` usage throughout | Refactor | No behavior change, safer |
| `cr.reason` shown in verbose output | Feature | Better debuggability of LLM criteria |
| `print_report()` one-liner | Cleanup | Cosmetic, no behavior change |
| Threshold constants hoisted | Minor fix | Avoids redundant object creation in loop |
