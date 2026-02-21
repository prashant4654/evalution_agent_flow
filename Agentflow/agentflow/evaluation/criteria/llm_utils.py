"""
Shared LLM calling utilities for criteria.

Provides LLMCallerMixin with _call_llm_score() used by
LLMJudgeCriterion, RubricBasedCriterion, and others.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger("agentflow.evaluation")


class LLMCallerMixin:
    """Mixin providing shared LLM calling logic for criteria.

    Handles litellm/openai fallback and JSON response parsing.
    All LLM-based criteria inherit from this.
    """

    async def _call_llm_score(self, prompt: str) -> tuple[float, str]:
        """Call LLM and return (score, reasoning).

        Converts the response through LiteLLMConverter so the text is
        extracted the same way the rest of the framework extracts it.

        Args:
            prompt: The evaluation prompt to send.

        Returns:
            Tuple of (score float 0-1, reasoning string).
        """
        try:
            from litellm import acompletion

            from agentflow.adapters.llm.litellm_converter import LiteLLMConverter

            try:
                response = await acompletion(
                    model=self.config.judge_model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.3,
                    response_format={"type": "json_object"},
                )
                message = await LiteLLMConverter().convert_response(response)
                text = message.text().strip()
                if not text:
                    raise ValueError("LLM returned empty content")
                result = json.loads(text)
                return float(result.get("score", 0.0)), result.get("reasoning", "")
            except Exception as e:
                logger.warning("litellm call failed: %s", e)

        except ImportError:
            pass

        try:
            from openai import AsyncOpenAI

            try:
                client = AsyncOpenAI()
                response = await client.chat.completions.create(
                    model=self.config.judge_model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.3,
                    response_format={"type": "json_object"},
                )
                text = (response.choices[0].message.content or "").strip()
                if not text:
                    raise ValueError("LLM returned empty content")
                result = json.loads(text)
                return float(result.get("score", 0.0)), result.get("reasoning", "")
            except Exception as e:
                logger.warning("openai call failed: %s", e)
                return 0.5, f"LLM call failed: {e}"

        except ImportError:
            pass

        logger.warning("No LLM library available, returning mock score")
        return 0.5, "No LLM available for evaluation"

    async def _call_llm_json(self, prompt: str) -> dict:
        """Call LLM and return full parsed JSON dict.

        Used by criteria that need more than just score+reasoning
        (e.g. hallucination needs 'hallucinations' list).

        Args:
            prompt: The evaluation prompt to send.

        Returns:
            Parsed JSON dict from LLM response.
        """
        try:
            from litellm import acompletion

            from agentflow.adapters.llm.litellm_converter import LiteLLMConverter

            try:
                response = await acompletion(
                    model=self.config.judge_model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.3,
                    response_format={"type": "json_object"},
                )
                message = await LiteLLMConverter().convert_response(response)
                text = message.text().strip()
                if not text:
                    raise ValueError("LLM returned empty content")
                return json.loads(text)
            except Exception as e:
                logger.warning("litellm call failed: %s", e)

        except ImportError:
            pass

        try:
            from openai import AsyncOpenAI

            try:
                client = AsyncOpenAI()
                response = await client.chat.completions.create(
                    model=self.config.judge_model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.3,
                    response_format={"type": "json_object"},
                )
                text = (response.choices[0].message.content or "").strip()
                if not text:
                    raise ValueError("LLM returned empty content")
                return json.loads(text)
            except Exception as e:
                logger.warning("openai call failed: %s", e)
                return {"score": 0.5, "reasoning": f"LLM call failed: {e}"}

        except ImportError:
            pass

        return {"score": 0.5, "reasoning": "No LLM available"}