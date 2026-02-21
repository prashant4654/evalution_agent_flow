# Architecture Cleanup — Steps 8–10

Structural improvements that enforce consistency, remove redundancy, and enable the reporter feature work.

---

## Step 8: BaseReporter ABC Enforcement

**Files:** `reporters/console.py`, `reporters/html.py`, `reporters/json.py`
**Severity:** Medium

### Root Cause

`BaseReporter` was defined in `reporters/base.py` as an ABC with an abstract `generate()` method, but **none of the four reporter classes inherited from it**. Each reporter was a standalone class with its own method signature for producing output.

### What Was Broken

- `ReporterManager` could not treat reporters polymorphically
- No contract enforcement — reporter method names and signatures varied
- The `BaseReporter` ABC was dead code

### The Fix

All four reporter classes now inherit from `BaseReporter`:

| Reporter | Before | After |
|----------|--------|-------|
| `ConsoleReporter` | `class ConsoleReporter:` | `class ConsoleReporter(BaseReporter):` |
| `HTMLReporter` | `class HTMLReporter:` | `class HTMLReporter(BaseReporter):` |
| `JSONReporter` | `class JSONReporter:` | `class JSONReporter(BaseReporter):` |
| `JUnitXMLReporter` | `class JUnitXMLReporter:` | `class JUnitXMLReporter(BaseReporter):` |

Each class implements:

```python
def generate(self, report: EvalReport, output_dir: str | None = None) -> str | None:
    """Produce output for this report. Returns file path if written, None otherwise."""
```

- `ConsoleReporter.generate()` calls `self.report(report)` and returns `None` (console output, no file)
- `HTMLReporter.generate()` writes HTML file, returns file path
- `JSONReporter.generate()` writes JSON file, returns file path
- `JUnitXMLReporter.generate()` writes XML file, returns file path

### Verification

97 reporter tests pass. `ReporterManager` instantiates all reporters and calls `generate()` uniformly.

---

## Step 9: Duplicate Collector Removal

**Deleted file:** `trajectory_collector.py` (top-level, outside `agentflow/`)
**Severity:** Low

### Root Cause

A file named `trajectory_collector.py` existed at the repository root (`Agentflow/trajectory_collector.py`) as a stale copy of the canonical version at `agentflow/evaluation/collectors/trajectory_collector.py`. This appears to have been created during early development or a copy-paste accident.

### What Was Broken

- **Import confusion** — Python could resolve `import trajectory_collector` to the wrong file depending on `sys.path`
- **Stale code** — top-level copy did not receive the START/END merging fix, leading to divergent behaviour
- **Maintenance burden** — changes needed to be applied in two places

### The Fix

Deleted `Agentflow/trajectory_collector.py`. The canonical location `agentflow/evaluation/collectors/trajectory_collector.py` is the sole version.

### Verification

All imports resolve to the evaluation package. `grep -r "from trajectory_collector" .` returns zero hits outside the evaluation module.

---

## Step 10: Shared Utilities + Manager Refactor

**Files:** `reporters/_utils.py` (new), `reporters/manager.py`
**Severity:** Medium

### Root Cause

Common operations were duplicated across reporter files:

- Timestamp formatting appeared in `console.py`, `html.py`, `json.py`, and `manager.py` (4 copies)
- Case display name logic was duplicated in 3 reporters
- Tool call normalisation was duplicated in `console.py` and `html.py`
- Parent directory creation was duplicated in `html.py`, `json.py`, and `manager.py`

Additionally, `ReporterManager` did not pass the new `ReporterConfig` fields to reporter constructors, making the config flags inert.

### The Fix

**Part A: `reporters/_utils.py`** (new file, 88 lines)

Centralised 7 utility functions:

| Function | Purpose | Used by |
|----------|---------|---------|
| `ensure_parent_dir(path)` | Create parent directories | html, json |
| `format_timestamp(ts, fmt)` | UNIX timestamp → formatted string | console, html, json, manager |
| `case_display_name(result)` | `name or eval_id` | console, html, json |
| `case_status_info(result)` | `(status_key, icon_char)` | console, html |
| `truncate(text, max_len)` | Truncate with ellipsis | console, html |
| `format_tool_calls(tool_calls)` | Normalise tool call display | console, html |
| `_compact_json(obj)` | Single-line JSON snippet | console |

**Part B: `reporters/manager.py` config flag passthrough**

The manager now bridges all `ReporterConfig` fields to reporter constructors:

```python
# Console
ConsoleReporter(
    include_trajectory=getattr(config, "include_trajectory", True),
    include_actual_response=getattr(config, "include_actual_response", True),
)

# JSON
JSONReporter(
    include_details=getattr(config, "include_details", True),
    include_trajectory=getattr(config, "include_trajectory", True),
    include_node_responses=getattr(config, "include_node_responses", True),
    include_actual_response=getattr(config, "include_actual_response", True),
    include_tool_call_details=getattr(config, "include_tool_call_details", True),
)

# HTML — same pattern as JSON
```

Uses `getattr(..., True)` for backward compatibility with older configs that lack the new fields.

### Verification

- All 4 reporters import from `_utils` successfully
- Config flags propagate end-to-end: `EvalConfig.reporter.include_node_responses = False` → JSON output omits node responses
- 97 reporter tests pass
