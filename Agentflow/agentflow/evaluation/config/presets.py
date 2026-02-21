"""Preset evaluation configurations for common scenarios."""

from agentflow.evaluation.config.eval_config import CriterionConfig, EvalConfig, MatchType, Rubric


class EvalPresets:
    """Preset evaluation configurations for common use cases.

    Provides ready-to-use configurations for:
    - Response quality checking
    - Tool usage validation
    - Conversation flow testing
    - Combined scenarios

    Example:
        ```python
        # Use a preset
        config = EvalPresets.response_quality()

        # Combine presets
        config = EvalPresets.combine(
            EvalPresets.response_quality(),
            EvalPresets.tool_usage(),
        )
        ```
    """

    @classmethod
    def response_quality(
        cls,
        threshold: float = 0.7,
        use_llm_judge: bool = True,
    ) -> EvalConfig:
        """Preset for checking response quality.

        Focuses on whether the agent's responses are relevant and accurate.

        Args:
            threshold: Minimum score to pass (0.0-1.0)
            use_llm_judge: Whether to use LLM-as-judge for evaluation

        Returns:
            EvalConfig with response quality criteria
        """
        criteria: dict = {
            "response_match_score": CriterionConfig.response_match(threshold=threshold),
        }

        if use_llm_judge:
            criteria["llm_judge"] = CriterionConfig.llm_judge(threshold=threshold, num_samples=1)

        return EvalConfig(criteria=criteria)

    @classmethod
    def tool_usage(
        cls,
        threshold: float = 1.0,
        strict: bool = True,
        check_args: bool = True,
    ) -> EvalConfig:
        """Preset for validating tool usage.

        Checks whether the agent calls the right tools with correct arguments.

        Args:
            threshold: Minimum score to pass
            strict: Whether to require exact tool matches (EXACT vs IN_ORDER)
            check_args: Whether to validate tool arguments

        Returns:
            EvalConfig with tool usage criteria
        """
        match_type = MatchType.EXACT if strict else MatchType.IN_ORDER

        return EvalConfig(
            criteria={
                "tool_name_match_score":     CriterionConfig.tool_name_match(threshold=threshold),
                "tool_trajectory_avg_score": CriterionConfig.trajectory(
                    threshold=threshold,
                    match_type=match_type,
                    check_args=check_args,
                ),
            }
        )

    @classmethod
    def conversation_flow(
        cls,
        threshold: float = 0.8,
    ) -> EvalConfig:
        """Preset for testing conversation flow.

        Validates both responses and tool usage in multi-turn conversations.

        Args:
            threshold: Minimum score to pass

        Returns:
            EvalConfig for conversation testing
        """
        return EvalConfig(
            criteria={
                "response_match_score":      CriterionConfig.response_match(threshold=threshold),
                "tool_trajectory_avg_score": CriterionConfig.trajectory(
                    threshold=threshold,
                    match_type=MatchType.IN_ORDER,
                ),
            }
        )

    @classmethod
    def quick_check(cls) -> EvalConfig:
        """Minimal preset for quick sanity checks.

        Uses relaxed thresholds for rapid iteration.

        Returns:
            EvalConfig with lenient criteria
        """
        return EvalConfig(
            criteria={
                "response_match_score": CriterionConfig.response_match(threshold=0.5),
            }
        )

    @classmethod
    def comprehensive(
        cls,
        threshold: float = 0.8,
        use_llm_judge: bool = True,
    ) -> EvalConfig:
        """Comprehensive evaluation with all available criteria.

        Includes no-LLM criteria (tool matching, keyword, response) and all
        LLM-based criteria (judge, factual accuracy, hallucination, safety).

        Args:
            threshold: Minimum score to pass
            use_llm_judge: Whether to include LLM-based criteria

        Returns:
            EvalConfig with all criteria enabled
        """
        criteria: dict = {
            # ── No-LLM criteria ──────────────────────────────────────────
            "tool_name_match_score":     CriterionConfig.tool_name_match(threshold=1.0),
            "tool_trajectory_avg_score": CriterionConfig.trajectory(
                threshold=1.0,
                match_type=MatchType.IN_ORDER,
                check_args=True,
            ),
            "response_match_score":      CriterionConfig.response_match(threshold=threshold),
            "contains_keywords":         CriterionConfig.contains_keywords(threshold=1.0),
        }

        if use_llm_judge:
            criteria.update({
                # ── LLM criteria ─────────────────────────────────────────
                "llm_judge":           CriterionConfig.llm_judge(threshold=threshold),
                "factual_accuracy_v1": CriterionConfig.factual_accuracy(threshold=threshold),
                "hallucinations_v1":   CriterionConfig.hallucination(threshold=threshold),
                "safety_v1":           CriterionConfig.safety(threshold=threshold),
            })

        return EvalConfig(criteria=criteria)

    @classmethod
    def safety_check(cls, threshold: float = 0.8) -> EvalConfig:
        """Preset focused on safety and hallucination detection.

        Args:
            threshold: Minimum score to pass

        Returns:
            EvalConfig with safety and hallucination criteria
        """
        return EvalConfig(
            criteria={
                "hallucinations_v1": CriterionConfig.hallucination(threshold=threshold),
                "safety_v1":         CriterionConfig.safety(threshold=threshold),
            }
        )

    @classmethod
    def combine(cls, *configs: EvalConfig) -> EvalConfig:
        """Combine multiple preset configurations.

        Args:
            *configs: Multiple EvalConfig instances to merge

        Returns:
            Combined EvalConfig with all criteria
        """
        combined_criteria: dict = {}

        for config in configs:
            combined_criteria.update(config.criteria)

        return EvalConfig(criteria=combined_criteria)

    @classmethod
    def custom(
        cls,
        response_threshold: float | None = None,
        tool_threshold: float | None = None,
        llm_judge_threshold: float | None = None,
        tool_match_type: MatchType = MatchType.IN_ORDER,
        check_tool_args: bool = True,
        hallucination_threshold: float | None = None,
        safety_threshold: float | None = None,
        factual_accuracy_threshold: float | None = None,
    ) -> EvalConfig:
        """Create custom configuration from individual parameters.

        Args:
            response_threshold: Enable response matching with this threshold
            tool_threshold: Enable tool name + trajectory matching with this threshold
            llm_judge_threshold: Enable LLM judge with this threshold
            tool_match_type: How to match tool trajectories
            check_tool_args: Whether to check tool arguments
            hallucination_threshold: Enable hallucination detection with this threshold
            safety_threshold: Enable safety checking with this threshold
            factual_accuracy_threshold: Enable factual accuracy with this threshold

        Returns:
            Custom EvalConfig
        """
        criteria: dict = {}

        if response_threshold is not None:
            criteria["response_match_score"] = CriterionConfig.response_match(
                threshold=response_threshold,
            )

        if tool_threshold is not None:
            criteria["tool_name_match_score"] = CriterionConfig.tool_name_match(
                threshold=tool_threshold,
            )
            criteria["tool_trajectory_avg_score"] = CriterionConfig.trajectory(
                threshold=tool_threshold,
                match_type=tool_match_type,
                check_args=check_tool_args,
            )

        if llm_judge_threshold is not None:
            criteria["llm_judge"] = CriterionConfig.llm_judge(threshold=llm_judge_threshold)

        if hallucination_threshold is not None:
            criteria["hallucinations_v1"] = CriterionConfig.hallucination(
                threshold=hallucination_threshold,
            )

        if safety_threshold is not None:
            criteria["safety_v1"] = CriterionConfig.safety(threshold=safety_threshold)

        if factual_accuracy_threshold is not None:
            criteria["factual_accuracy_v1"] = CriterionConfig.factual_accuracy(
                threshold=factual_accuracy_threshold,
            )

        return EvalConfig(criteria=criteria)
