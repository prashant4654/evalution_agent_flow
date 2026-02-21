"""
Conversation goals criterion — evaluates whether goals were achieved
across a full multi-turn conversation transcript.

Unlike LLMJudgeCriterion (which compares a single response to an expected
response), this criterion receives the entire conversation history and checks
whether each stated goal was addressed at any point during the conversation.

This is the conversation-aware equivalent of DeepEval's
ConversationCompletenessMetric.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from agentflow.evaluation.criteria.base import BaseCriterion
from agentflow.evaluation.criteria.llm_utils import LLMCallerMixin
from agentflow.evaluation.eval_result import CriterionResult

if TYPE_CHECKING:
    from agentflow.evaluation.dataset.eval_set import EvalCase
    from agentflow.evaluation.execution.result import ExecutionResult

logger = logging.getLogger("agentflow.evaluation")

CONVERSATION_GOALS_PROMPT = """You are evaluating whether an AI assistant achieved specific goals across a multi-turn conversation.

CONVERSATION TRANSCRIPT:
{conversation}

GOALS TO ACHIEVE:
{goals}

For each goal, determine if it was achieved at any point during the conversation — not just in the final message.

Respond with a JSON object:
{{
    "score": <float 0.0 to 1.0, where 1.0 = all goals achieved, 0.0 = none achieved>,
    "achieved_goals": ["<exact goal text>", ...],
    "unachieved_goals": ["<exact goal text>", ...],
    "reasoning": "<brief explanation covering each goal>"
}}

Score = number_of_achieved_goals / total_goals.
"""


class ConversationGoalsCriterion(LLMCallerMixin, BaseCriterion):
    """Evaluate whether goals were achieved across a full multi-turn conversation.

    The criterion receives the complete conversation transcript as
    ``actual_response`` (set by ``UserSimulator._evaluate_simulation``) and
    a semicolon-separated list of goals as the expected response.  The LLM
    judge checks whether each goal was addressed *anywhere* in the
    conversation — not just in the final message.

    Score: achieved_goals / total_goals  (0.0 – 1.0)

    Example::

        from agentflow.evaluation import (
            ConversationGoalsCriterion, CriterionConfig, UserSimulator
        )

        judge = ConversationGoalsCriterion(
            config=CriterionConfig(threshold=0.7)
        )
        simulator = UserSimulator(
            model="gemini/gemini-2.5-flash",
            criteria=[judge],
        )
        result = await simulator.run(graph, scenario)
        print(result.criterion_scores["conversation_goals_achieved"])
    """

    name = "conversation_goals_achieved"
    description = "LLM-based evaluation of goal achievement across the full conversation"

    async def evaluate(
        self,
        actual: ExecutionResult,
        expected: EvalCase,
    ) -> CriterionResult:
        try:
            conversation_transcript = actual.actual_response
            goals_text = self._extract_goals(expected)

            if not goals_text:
                return CriterionResult.success(
                    criterion=self.name,
                    score=1.0,
                    threshold=self.threshold,
                    details={"note": "No goals defined — skipping evaluation"},
                )

            prompt = CONVERSATION_GOALS_PROMPT.format(
                conversation=conversation_transcript,
                goals=goals_text,
            )

            result_dict = await self._call_llm_json(prompt)
            score = float(result_dict.get("score", 0.0))

            return CriterionResult.success(
                criterion=self.name,
                score=score,
                threshold=self.threshold,
                details={
                    "achieved_goals": result_dict.get("achieved_goals", []),
                    "unachieved_goals": result_dict.get("unachieved_goals", []),
                    "reasoning": result_dict.get("reasoning", ""),
                    "reason": result_dict.get("reasoning", ""),
                    "judge_model": self.config.judge_model,
                },
            )

        except Exception as e:
            logger.error("ConversationGoalsCriterion evaluation failed: %s", e)
            return CriterionResult.failure(criterion=self.name, error=str(e))

    def _extract_goals(self, expected: EvalCase) -> str:
        """Extract semicolon-separated goals string from EvalCase."""
        for invocation in expected.conversation:
            if invocation.expected_final_response:
                return invocation.expected_final_response.get_text()
        return ""
