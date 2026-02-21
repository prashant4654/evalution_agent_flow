# Schema Changes — Before / After

Comparison of data model schemas showing exactly what changed in each model class.

---

## 1. ExecutionResult

**File:** `agentflow/evaluation/execution/result.py`

### Before (plain Python class)

```
class ExecutionResult:
    tool_calls: list[ToolCall]
    trajectory: list[TrajectoryStep]   # TOOL-only steps
    actual_response: str
```

- No validation
- Manual `__init__` with default values
- `to_dict()` hand-written, prone to drift

### After (Pydantic BaseModel)

```
class ExecutionResult(BaseModel):
    tool_calls:       list[ToolCall]          = Field(default_factory=list)
    trajectory:       list[TrajectoryStep]    = Field(default_factory=list)   # NODE + TOOL
    messages:         list[dict[str, Any]]    = Field(default_factory=list)   # NEW
    actual_response:  str                     = ""
    node_responses:   list[NodeResponseData]  = Field(default_factory=list)   # NEW
    node_visits:      list[str]               = Field(default_factory=list)   # NEW
    duration_seconds: float                   = 0.0                           # NEW

    @property
    def tool_trajectory(self) -> list[TrajectoryStep]:
        """Filter to TOOL-only steps."""
```

**New fields:** `messages`, `node_responses`, `node_visits`, `duration_seconds`
**Changed:** `trajectory` now includes NODE + TOOL (was TOOL-only)
**Added:** `tool_trajectory` property for backward-compatible TOOL-only access
**Deprecated:** `to_dict()` → delegates to `model_dump()`

---

## 2. NodeResponseData (NEW)

**File:** `agentflow/evaluation/execution/result.py`

```
class NodeResponseData(BaseModel):
    node_name:      str             = ""
    input_messages: list[dict]      = Field(default_factory=list)
    response_text:  str             = ""
    has_tool_calls: bool            = False
    tool_call_names: list[str]      = Field(default_factory=list)
    is_final:       bool            = False
    timestamp:      float           = 0.0
```

**Purpose:** Pydantic-serialisable snapshot of a single AI-node invocation, replacing the `NodeResponse` dataclass for cross-boundary data transfer.

**Relationship to `NodeResponse` dataclass:** `NodeResponse` is an internal `@dataclass` in `trajectory_collector.py`. The evaluator's `_execution_from_collector()` converts each `NodeResponse` → `NodeResponseData` for inclusion in `ExecutionResult`.

---

## 3. EvalCaseResult

**File:** `agentflow/evaluation/eval_result.py`

### Before

```
class EvalCaseResult(BaseModel):
    eval_id:            str
    name:               str
    passed:             bool
    criterion_results:  list[CriterionResult]
    actual_trajectory:  list[dict]
    actual_tool_calls:  list[dict]
    actual_response:    str
    duration_seconds:   float
    error:              str | None
    metadata:           dict
```

### After

```
class EvalCaseResult(BaseModel):
    eval_id:            str
    name:               str
    passed:             bool
    criterion_results:  list[CriterionResult]
    actual_trajectory:  list[dict]
    actual_tool_calls:  list[dict]
    actual_response:    str
    messages:           list[dict[str, Any]]    = Field(default_factory=list)   # NEW
    node_responses:     list[dict[str, Any]]    = Field(default_factory=list)   # NEW
    node_visits:        list[str]               = Field(default_factory=list)   # NEW
    duration_seconds:   float
    error:              str | None
    metadata:           dict
```

**New fields:** `messages`, `node_responses`, `node_visits`

**`success()` classmethod signature change:**

```python
# Before
@classmethod
def success(cls, eval_id, name, criterion_results, actual_trajectory,
            actual_tool_calls, actual_response, duration_seconds, metadata)

# After — added keyword-only params
@classmethod
def success(cls, eval_id, name, criterion_results, actual_trajectory,
            actual_tool_calls, actual_response, duration_seconds, metadata,
            messages=None, node_responses=None, node_visits=None)
```

---

## 4. ReporterConfig

**File:** `agentflow/evaluation/config/eval_config.py`

### Before

```
class ReporterConfig(BaseModel):
    enabled:             bool = True
    output_dir:          str  = "eval_reports"
    console:             bool = True
    json_report:         bool = True
    html:                bool = False
    junit_xml:           bool = False
    verbose:             bool = False
    include_details:     bool = True
    include_trajectory:  bool = True
```

### After

```
class ReporterConfig(BaseModel):
    enabled:                  bool = True
    output_dir:               str  = "eval_reports"
    console:                  bool = True
    json_report:              bool = True
    html:                     bool = False
    junit_xml:                bool = False
    verbose:                  bool = False
    include_details:          bool = True
    include_trajectory:       bool = True
    include_node_responses:   bool = True    # NEW
    include_actual_response:  bool = True    # NEW
    include_tool_call_details: bool = True   # NEW
    timestamp_files:          bool = True    # NEW
```

**New fields:** `include_node_responses`, `include_actual_response`, `include_tool_call_details`, `timestamp_files`

---

## 5. TrajectoryCollector (Internal State)

**File:** `agentflow/evaluation/collectors/trajectory_collector.py`

### Before

```
class TrajectoryCollector:
    trajectory:     list[TrajectoryStep]
    tool_calls:     list[ToolCall]
    node_visits:    list[str]
    node_responses: list[NodeResponse]
    final_response: str
    events:         list[EventModel]
    start_time:     float | None
    end_time:       float | None
```

### After

```
class TrajectoryCollector:
    trajectory:          list[TrajectoryStep]
    tool_calls:          list[ToolCall]
    node_visits:         list[str]
    node_responses:      list[NodeResponse]
    final_response:      str
    events:              list[EventModel]
    start_time:          float | None
    end_time:            float | None
    _pending_tool_calls: dict[str, dict]       # NEW — internal START/END merge buffer
```

**New internal field:** `_pending_tool_calls` — dictionary keyed by `tool_call_id`, used to park START events until the corresponding END event arrives. Cleared on `reset()`.

---

## Summary of New Fields

| Model | Field | Type | Default | Added in Step |
|-------|-------|------|---------|---------------|
| `ExecutionResult` | `messages` | `list[dict[str, Any]]` | `[]` | 3 |
| `ExecutionResult` | `node_responses` | `list[NodeResponseData]` | `[]` | 3 |
| `ExecutionResult` | `node_visits` | `list[str]` | `[]` | 3 |
| `ExecutionResult` | `duration_seconds` | `float` | `0.0` | 7 |
| `NodeResponseData` | *(entire class)* | `BaseModel` | — | 3, 7 |
| `EvalCaseResult` | `messages` | `list[dict[str, Any]]` | `[]` | 3 |
| `EvalCaseResult` | `node_responses` | `list[dict[str, Any]]` | `[]` | 3 |
| `EvalCaseResult` | `node_visits` | `list[str]` | `[]` | 3 |
| `ReporterConfig` | `include_node_responses` | `bool` | `True` | 14 |
| `ReporterConfig` | `include_actual_response` | `bool` | `True` | 14 |
| `ReporterConfig` | `include_tool_call_details` | `bool` | `True` | 14 |
| `ReporterConfig` | `timestamp_files` | `bool` | `True` | 14 |
| `TrajectoryCollector` | `_pending_tool_calls` | `dict[str, dict]` | `{}` | 6 |
