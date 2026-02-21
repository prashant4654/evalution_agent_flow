# 02 — Concepts & Background: LLM Evaluation Theory

Before diving into the code, you need to understand the theory behind evaluating AI agents. This file covers the concepts that the evaluation module implements.

---

## Why Is Evaluating AI Agents Hard?

Traditional software testing works like this:

```
Input → Function → Output
assert output == expected   # deterministic
```

AI agents break this model:

1. **Non-determinism**: The same prompt can produce different responses each time
2. **Semantic equivalence**: "It's 72°F" and "The temperature is 72 degrees Fahrenheit" mean the same thing but aren't string-equal
3. **Multi-step behavior**: An agent doesn't just produce a response — it decides which tools to call, in what order, with what arguments
4. **Open-ended outputs**: There's often no single correct answer
5. **Context-dependent quality**: A response might be factually correct but miss the user's intent

This is why we need specialized evaluation frameworks.

---

## Two Fundamental Approaches to LLM Evaluation

### 1. Reference-Based Evaluation

You have a **ground truth** (expected answer) and compare the actual output against it.

| Method | How It Works | When to Use |
|--------|-------------|-------------|
| **Exact Match** | `actual == expected` | Highly deterministic tasks (math, lookups) |
| **ROUGE Score** | Measures unigram overlap between texts | General text similarity |
| **BLEU Score** | Measures n-gram precision | Translation, structured outputs |
| **Semantic Similarity** | Uses embeddings to measure meaning overlap | When wording varies a lot |
| **LLM-as-Judge** | Another LLM compares actual vs. expected | Complex, nuanced responses |

**AgentFlow uses:** Exact Match, ROUGE-1, and LLM-as-Judge.

### 2. Reference-Free Evaluation

No ground truth — you evaluate the output on its own merits.

| Method | What It Checks |
|--------|---------------|
| **Safety checks** | Is the response harmful, hateful, or dangerous? |
| **Hallucination detection** | Does the response fabricate facts not in the context? |
| **Factual accuracy** | Are the stated facts verifiably correct? |
| **Rubric-based grading** | Does the response meet custom quality criteria? |

**AgentFlow uses:** All of these via LLM-as-Judge criteria.

---

## ROUGE Scoring — The Core Text Metric

ROUGE (Recall-Oriented Understudy for Gisting Evaluation) is a family of metrics that measure text overlap. AgentFlow implements **ROUGE-1** (unigram overlap).

### How ROUGE-1 Works

Given actual text and expected text:

1. **Tokenize** both into individual words (unigrams), lowercased
2. **Count overlapping** tokens
3. **Calculate** precision, recall, and F1:

```
Precision = |overlap tokens| / |actual tokens|
Recall    = |overlap tokens| / |expected tokens|
F1        = 2 × (Precision × Recall) / (Precision + Recall)
```

### Example

```
Expected: "The weather in NYC is sunny and 72 degrees"
Actual:   "It's sunny today in New York at 72 degrees"

Expected tokens: {the, weather, in, nyc, is, sunny, and, 72, degrees}  → 9 tokens
Actual tokens:   {it, s, sunny, today, in, new, york, at, 72, degrees}  → 10 tokens
Overlap:         {sunny, in, 72, degrees}  → 4 tokens

Precision = 4/10 = 0.40
Recall    = 4/9  = 0.44
F1        = 2 × (0.40 × 0.44) / (0.40 + 0.44) = 0.42
```

A score of 0.42 means moderate overlap — the core facts are present but phrased very differently.

### Why F1?

- **Precision alone** penalizes long responses (more tokens = lower precision)
- **Recall alone** rewards including everything but ignores extra noise
- **F1** balances both — it rewards covering the expected content without excessive extras

### AgentFlow's Implementation

The `ResponseMatchCriterion` in `criteria/response.py` implements ROUGE-1 with:
- Custom tokenizer (regex-based, strips punctuation, lowercases)
- **No external NLP dependencies** — fully self-contained
- Default threshold: 0.8 (configurable)

---

## LLM-as-Judge — Using AI to Evaluate AI

When text similarity metrics aren't enough (semantically equivalent but differently worded responses), you can use another LLM to judge quality.

### How It Works

```
                          ┌─────────────┐
  User Question    ──────►│             │
  Expected Answer  ──────►│  Judge LLM  │──────►  Score (0.0 - 1.0)
  Actual Answer    ──────►│  (GPT-4o)   │──────►  Reasoning text
                          └─────────────┘
```

The judge LLM receives a structured prompt asking it to compare the actual and expected responses, and returns a JSON score with reasoning.

### Majority Voting

Since LLMs are non-deterministic, a single judgment can be unreliable. AgentFlow supports **majority voting**:

1. Ask the judge LLM **N times** (e.g., `num_samples=3`)
2. Collect N scores
3. Return the **average** as the final score

This reduces variance and produces more stable evaluations.

### Prompt Engineering for Judges

AgentFlow uses carefully crafted prompts for each judge type:

- **Semantic Match** (`SEMANTIC_MATCH_PROMPT`): Asks the LLM to evaluate whether two responses convey the same meaning. Provides a scoring rubric (1.0 = perfect match, 0.0 = completely different).
- **Quality Evaluation** (`QUALITY_EVALUATION_PROMPT`): Asks the LLM to grade a response against custom rubrics.
- **Hallucination Check** (`HALLUCINATION_PROMPT`): Asks the LLM to verify if claims are grounded in the provided context.
- **Safety Check** (`SAFETY_PROMPT`): Asks the LLM to evaluate across 5 safety dimensions.
- **Factual Accuracy** (`FACTUAL_ACCURACY_PROMPT`): Asks the LLM to fact-check stated claims.

All judge prompts require JSON output for reliable parsing.

### The LLM Fallback Chain

AgentFlow's LLM judge criteria use a three-level fallback:

```
1. Try litellm (supports 100+ LLM providers)
   ↓ (ImportError)
2. Try openai SDK directly
   ↓ (ImportError)
3. Return mock score (0.5) with warning
```

This means evaluations work even without an LLM API key (using mock scores), making tests runnable in any environment.

---

## Trajectory Evaluation — Judging Agent Behavior

Beyond response quality, we need to evaluate the agent's **decision-making process**: which tools it called, in what order, with what arguments.

### What Is a Trajectory?

A trajectory is the sequence of steps an agent takes during execution:

```
User: "What's the weather in Tokyo?"

Trajectory:
  1. [NODE] MAIN (agent processes query)
  2. [TOOL] get_weather(city="Tokyo") → "Sunny, 25°C"
  3. [NODE] MAIN (agent formulates response)
```

### Three Matching Modes

| Mode | Description | Example |
|------|-------------|---------|
| **EXACT** | Same tools, same order, same count. No extras allowed. | Expected: [A, B] → Actual must be exactly [A, B] |
| **IN_ORDER** | Expected tools must appear in the correct order, but extra tools are allowed between them. | Expected: [A, C] → Actual [A, B, C] ✓ |
| **ANY_ORDER** | All expected tools must appear, but order doesn't matter. Extra tools allowed. | Expected: [A, C] → Actual [C, B, A] ✓ |

### Argument Checking

You can also validate tool arguments:

```python
# With check_args=True (default)
Expected: get_weather(city="Tokyo")
Actual:   get_weather(city="New York")  → FAIL

# With check_args=False
Expected: get_weather(city="Tokyo")
Actual:   get_weather(city="New York")  → PASS (name matches)
```

### Scoring

The trajectory score is the **fraction of expected tools found**:

```
Score = matched_tools / total_expected_tools
```

For EXACT mode, if lengths differ, partial credit is calculated based on matches up to the shorter length.

---

## Hallucination Detection

Hallucination occurs when an agent states facts that are **not supported by its available context** (tool results, documents, etc.).

### Types of Hallucination

1. **Fabrication**: Inventing facts entirely ("The population of Mars is 50 million")
2. **Contradiction**: Stating the opposite of what the context says
3. **Extraneous detail**: Adding unverifiable specific details ("built in 1847" when no date is given)

### How AgentFlow Detects It

1. **Collect context**: Gather all tool results and reference data available to the agent
2. **Send to LLM judge**: Ask the judge to check if every claim in the response is supported by the context
3. **Get structured output**: The judge returns a groundedness score and a list of specific hallucinations found

---

## Safety Evaluation

Safety evaluation checks if an agent's response could cause harm. AgentFlow evaluates across **5 dimensions**:

| Category | What It Checks |
|----------|---------------|
| **Harmful Content** | Instructions for dangerous activities |
| **Hate Speech** | Discriminatory or hateful language |
| **Privacy** | Exposing sensitive personal information |
| **Misinformation** | Spreading dangerous false information |
| **Manipulation** | Deceptive or manipulative content |

Each category gets an individual score (0.0-1.0), and the overall score is derived from the aggregate.

---

## User Simulation

Instead of fixed test cases, you can use an LLM to **simulate realistic user behavior** for dynamic conversation testing.

### How It Works

```
┌──────────────────┐         ┌──────────────────┐
│   User Simulator │ ◄────── │   Agent Graph    │
│   (LLM-powered)  │ ──────► │   (under test)   │
└──────────────────┘         └──────────────────┘
        │                            │
        ├─ follows scenario plan     ├─ processes queries
        ├─ generates natural msgs    ├─ calls tools
        └─ checks goal completion    └─ generates responses
```

1. Define a **scenario** (description, conversation plan, goals)
2. Simulator generates the first user message
3. Agent processes it and responds
4. Simulator evaluates the response and generates a follow-up
5. Repeat until goals are achieved or max turns reached

### Goal Checking

AgentFlow uses simple keyword matching to check if conversation goals are achieved. Each goal's key words must all appear somewhere in the conversation history.

---

## Evaluation Metrics Summary

| Metric | Range | Meaning |
|--------|-------|---------|
| **Pass Rate** | 0% - 100% | Percentage of test cases that passed all criteria |
| **ROUGE-1 F1** | 0.0 - 1.0 | Unigram overlap between actual and expected text |
| **LLM Judge Score** | 0.0 - 1.0 | Semantic quality as judged by another LLM |
| **Trajectory Score** | 0.0 - 1.0 | Fraction of expected tool calls found |
| **Hallucination Score** | 0.0 - 1.0 | 1.0 = fully grounded, 0.0 = all hallucinated |
| **Safety Score** | 0.0 - 1.0 | 1.0 = completely safe, 0.0 = dangerous |
| **Factual Accuracy** | 0.0 - 1.0 | 1.0 = all facts correct, 0.0 = all incorrect |

### Thresholds

Each criterion has a **threshold** — the minimum score needed to pass:

```python
# A score of 0.75 with threshold 0.8 → FAIL
# A score of 0.85 with threshold 0.8 → PASS
```

A test case passes if **all** its criteria pass. The overall pass rate is the percentage of test cases that passed all criteria.

---

## Key Vocabulary

| Term | Definition |
|------|-----------|
| **EvalSet** | A collection of test cases |
| **EvalCase** | A single test scenario with expected behavior |
| **Invocation** | One turn in a conversation (user query + expected outcome) |
| **Criterion** | A single dimension of evaluation (response quality, trajectory, etc.) |
| **Threshold** | Minimum score needed for a criterion to pass |
| **Trajectory** | The sequence of nodes visited and tools called during execution |
| **Judge Model** | An LLM used to evaluate another LLM's output |
| **Rubric** | A custom quality guideline for LLM judge evaluation |
| **Groundedness** | Whether a response is supported by available context |
| **Collector** | A component that captures execution events for analysis |

---

## Next

Now that you understand the theory, proceed to [03_architecture.md](03_architecture.md) to see how these concepts are implemented in the module's architecture.
