"""Action planner mapping issues to actions."""

from dataclasses import dataclass
from typing import List


@dataclass
class ActionPlan:
    """
    Plan of actions based on evaluation issues.

    Attributes:
        needs_rewrite: Whether query needs rewriting
        rewrite_hint: Hint for rewriting
        needs_deeper_retrieval: Whether to explore more deeply
        needs_rerank: Whether to rerank sources
        stop: Whether to stop processing
    """

    needs_rewrite: bool = False
    rewrite_hint: str = ""
    needs_deeper_retrieval: bool = False
    needs_rerank: bool = False
    stop: bool = False


class ActionPlanner:
    """
    Maps evaluator issues to actionable plans.

    This is the bridge between evaluation and system behavior.
    """

    # Maps issue keywords to actions
    ISSUE_ACTION_MAP = {
        "missing": "deeper_retrieval",
        "incomplete": "deeper_retrieval",
        "unfaithful": "rerank",
        "contradict": "rerank",
        "ambiguous": "rewrite",
        "unclear": "rewrite",
        "off-topic": "rewrite",
    }

    @classmethod
    def from_issues(cls, issues: List[str]) -> ActionPlan:
        """
        Create action plan from evaluation issues.

        Args:
            issues: List of issues from evaluator

        Returns:
            ActionPlan with required actions
        """
        plan = ActionPlan()

        for issue in issues:
            issue_lower = issue.lower()

            # Check for missing/incomplete content
            if "missing" in issue_lower or "incomplete" in issue_lower:
                plan.needs_deeper_retrieval = True

            # Check for unfaithfulness/contradiction
            if "unfaithful" in issue_lower or "contradict" in issue_lower:
                plan.needs_rerank = True

            # Check for ambiguous/unclear
            if "ambiguous" in issue_lower or "unclear" in issue_lower:
                plan.needs_rewrite = True
                if not plan.rewrite_hint:
                    plan.rewrite_hint = issue

            # Check for off-topic
            if "off-topic" in issue_lower:
                plan.needs_rewrite = True
                if not plan.rewrite_hint:
                    plan.rewrite_hint = issue

        return plan

    @classmethod
    def should_stop(cls, issues: List[str]) -> bool:
        """
        Check if processing should stop based on issues.

        Args:
            issues: List of issues

        Returns:
            True if issues suggest stopping
        """
        return len(issues) == 0
