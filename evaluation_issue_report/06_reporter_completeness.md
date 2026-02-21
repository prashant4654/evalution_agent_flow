# Reporter Completeness — Steps 11–14

Bringing all four reporters to feature-parity with the enriched execution data model.

---

## Step 11: Console Reporter Rich Display

**File:** `reporters/console.py` (342 lines)
**Severity:** Medium

### Before

The console reporter displayed:
- Case name + pass/fail status
- Per-criterion score and threshold
- Summary statistics

It did **not** display: agent responses, tool calls, trajectory, node responses, or criterion reasons.

### After

`_print_case()` now renders **five rich display sections** (controlled by config flags):

#### 1. Agent Response

When `include_actual_response=True` and the case has `actual_response`:
```
  ┌─ Agent Response ──────────────────────────────
  │ The weather in New York City is sunny.
  └────────────────────────────────────────────────
```

#### 2. Tool Calls

When tool calls are present, displayed via `format_tool_calls()`:
```
  Tools called:
    • get_weather(location="New York City") → "The weather in New York City is sunny"
```

#### 3. Trajectory Timeline

When `include_trajectory=True`:
```
  Trajectory (4 steps):
    [NODE] __start__
    [NODE] MAIN
    [TOOL] get_weather args={'location': 'New York City'}
    [NODE] MAIN
```

#### 4. Node Responses

When node responses are present, with `[FINAL]` markers:
```
  Node responses:
    __start__: "" (no tool calls)
    MAIN: "" (tool_calls: 1)
    MAIN: "The weather in New York City is sunny." [FINAL]
```

#### 5. Criterion Details with Reason

Each criterion now shows its reason when available:
```
    ✓ response_match_score           1.00 / 0.30
      → The actual response is semantically identical to the expected response.
```

### Additional Changes

- Per-instance `_C` color holder prevents shared mutable state bugs when multiple `ConsoleReporter` instances exist
- Footer uses `format_timestamp()` from shared `_utils`

---

## Step 12: HTML Reporter Rich Display

**File:** `reporters/html.py` (687 lines)
**Severity:** Medium

### Before

The HTML reporter displayed:
- Summary statistics (total/pass/fail/error counts, progress bar)
- Expandable case cards with criterion scores and error messages
- Filter buttons for pass/fail/error

It did **not** display: agent responses, tool call details, execution trajectory, node responses, or criterion reasons.

### After

`_render_case()` now builds **five expandable `<details>` sections** inside each case card:

#### 1. Agent Response (`<details open>`)

```html
<details class="detail-section" open>
  <summary>Agent Response</summary>
  <div class="response-box">The weather in New York City is sunny.</div>
</details>
```

Styled with `response-box`: monospace, light grey background, max-height 200px with scroll.

#### 2. Tool Calls Table

```html
<details class="detail-section">
  <summary>Tool Calls (1)</summary>
  <table class="tool-table">
    <thead><tr><th>Tool</th><th>Arguments</th><th>Result</th></tr></thead>
    <tbody>
      <tr><td>get_weather</td><td>{"location": "New York City"}</td><td>The weather...</td></tr>
    </tbody>
  </table>
</details>
```

Styled with `tool-table`: full-width, collapsed borders, monospace cells.

#### 3. Execution Trajectory Timeline

```html
<details class="detail-section">
  <summary>Execution Trajectory (4 steps)</summary>
  <div class="trajectory-timeline">
    <div class="traj-step node"><span class="traj-label">[NODE]</span><span class="traj-detail">...</span></div>
    <div class="traj-step tool"><span class="traj-label">[TOOL]</span><span class="traj-detail">...</span></div>
  </div>
</details>
```

Styled with CSS timeline: left border, coloured dots (indigo for NODE, amber for TOOL).

#### 4. Node Responses

```html
<details class="detail-section">
  <summary>Node Responses (3)</summary>
  <div class="node-box">
    <span class="node-box-title">MAIN</span>
    <p>The weather in New York City is sunny.</p>
  </div>
</details>
```

Styled with `node-box`: blue-tinted background, bold node name.

#### 5. Criterion Reasons

Each criterion item now includes a reason div:
```html
<div class="criterion-item">
  <span class="criterion-icon">✓</span>
  <span class="criterion-name">response_match_score</span>
  <span class="criterion-score">1.00 / 0.30</span>
</div>
<div class="criterion-reason">Semantically identical...</div>
```

### New CSS Styles

| Class | Purpose |
|-------|---------|
| `.detail-section` | Expandable sections with styled `<summary>` |
| `.response-box` | Monospace, scrollable agent response display |
| `.tool-table` | Bordered table for tool call data |
| `.trajectory-timeline` | Left-bordered timeline container |
| `.traj-step` | Timeline entry with colour-coded dot |
| `.node-box` | Blue-tinted box for node response display |
| `.criterion-reason` | Muted text below criterion scores |

### Constructor Flags

All sections are conditionally rendered based on constructor arguments:
- `include_actual_response` → Agent Response section
- `include_tool_call_details` → Tool Calls section
- `include_trajectory` → Trajectory section
- `include_node_responses` → Node Responses section

---

## Step 13: JSON `include_trajectory` Consistency Fix

**File:** `reporters/json.py` (258 lines)
**Severity:** Medium

### Before

The JSON reporter's `to_dict()` method only stripped the `actual_trajectory` field when `include_trajectory=False`. Other execution data (`actual_tool_calls`, `node_responses`, `actual_response`) was always included regardless of any flags.

### After

`to_dict()` now consistently strips fields based on all five flags:

```python
def to_dict(self, report):
    data = report.model_dump()
    for case in data.get("results", []):
        if not self.include_details:
            case.pop("details", None)
        if not self.include_trajectory:
            case.pop("actual_trajectory", None)
        if not self.include_tool_call_details:
            case.pop("actual_tool_calls", None)
        if not self.include_node_responses:
            case.pop("node_responses", None)
        if not self.include_actual_response:
            case.pop("actual_response", None)
    return data
```

### Constructor Flags

| Flag | Fields stripped when False |
|------|--------------------------|
| `include_details` | `details` from each criterion result |
| `include_trajectory` | `actual_trajectory` |
| `include_tool_call_details` | `actual_tool_calls` |
| `include_node_responses` | `node_responses` |
| `include_actual_response` | `actual_response` |

---

## Step 14: ReporterConfig New Fields

**File:** `config/eval_config.py` (403 lines)
**Severity:** Low

### Before

`ReporterConfig` had these content-control fields:
- `include_details: bool = True`
- `include_trajectory: bool = True`
- `verbose: bool = False`

No control over node responses, actual responses, or tool call details.

### After

Three new boolean fields added:

```python
class ReporterConfig(BaseModel):
    # ... existing fields ...
    include_node_responses: bool = True
    include_actual_response: bool = True
    include_tool_call_details: bool = True
    timestamp_files: bool = True
```

### Config Example

```python
EvalConfig(
    reporter=ReporterConfig(
        enabled=True,
        html=True,
        json_report=True,
        include_trajectory=True,
        include_node_responses=True,       # NEW
        include_actual_response=True,       # NEW
        include_tool_call_details=True,     # NEW
    )
)
```

### Propagation Chain

```
EvalConfig.reporter (ReporterConfig)
  → ReporterManager.__init__(config)
    → _run_console(): ConsoleReporter(include_actual_response=...)
    → _run_json():    JSONReporter(include_node_responses=..., ...)
    → _run_html():    HTMLReporter(include_tool_call_details=..., ...)
```

All flags use `getattr(config, field, True)` for backward compatibility — older configs without the new fields default to `True` (show everything).
