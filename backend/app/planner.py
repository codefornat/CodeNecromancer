"""Grounded recovery plans: AI may prioritize, but cannot invent recovery text."""
from typing import Literal

from pydantic import BaseModel, Field

from app.config import settings
from app.providers import AIProvider, Availability, Decision, ProviderError


BENEFITS = {
    "syntax": "Restore parseable Python source after manual correction and verification.",
    "documentation": "Make the purpose and usage of the affected code easier to understand.",
    "complexity": "Reduce branching complexity in the affected function after manual refactoring.",
    "code_quality": "Make long functions easier to review and maintain.",
    "dependency_hygiene": "Record dependency requirements; this does not verify dependency safety.",
    "test_presence": "Establish test files for future verification; coverage and passing tests remain unmeasured.",
}


class RelatedFinding(BaseModel):
    severity: str
    category: str
    file: str | None
    line: int | None
    explanation: str
    remediation: str


class Recommendation(BaseModel):
    id: str
    finding_index: int
    related_finding: RelatedFinding
    priority: Literal["high", "medium", "low"]
    explanation: str
    suggested_remediation: str
    estimated_difficulty: Literal["easy", "moderate", "hard"]
    expected_benefit: str
    affected_files: list[str]
    source: Literal["ai", "rule_based"]


class PlanContent(BaseModel):
    source: Literal["ai", "rule_based", "mixed"]
    model: str | None
    note: str
    recommendations: list[Recommendation]


class RecoveryPlan(PlanContent):
    id: str
    project_id: str
    created_at: str
    completed_ids: list[str] = Field(default_factory=list)


def generate_plan(analysis: dict, provider: AIProvider) -> PlanContent:
    findings = analysis["findings"]
    decisions: dict[int, Decision] = {}
    eligible = [i for i, finding in enumerate(findings) if finding["category"] in BENEFITS]
    # No names, source, free-text findings, paths, or repository metadata enter prompts.
    selected = sorted(eligible, key=lambda i: (0 if findings[i]["category"] == "syntax" else 1, i))[:min(settings.planner_max_findings, max(1, settings.ollama_context_tokens // 200))]
    status = provider.availability() if selected else Availability(available=False, model=settings.ollama_model, reason="No supported findings require AI prioritization")
    note = status.reason
    if selected and status.available:
        try:
            safe_data = [{"finding_id": i, "category": findings[i]["category"], "severity": findings[i]["severity"] if findings[i]["severity"] in {"high", "medium", "low"} else "low"} for i in selected]
            response = provider.recommend(safe_data)
            ids = [item.finding_id for item in response.recommendations]
            if len(ids) != len(set(ids)) or set(ids) != set(selected):
                raise ProviderError("AI finding references did not match the supplied findings")
            decisions = {item.finding_id: item for item in response.recommendations}
            note = "AI-prioritized estimates; explanations and actions are grounded in the static findings. Remaining findings use rules. No repairs have been performed."
        except ProviderError as exc:
            note = f"{exc}. Used deterministic rule-based planning instead."
    recommendations = []
    for i, finding in enumerate(findings):
        decision = decisions.get(i)
        priority = finding["severity"] if finding["severity"] in {"high", "medium", "low"} else "low"
        recommendations.append(Recommendation(
            id=f"finding-{i}", finding_index=i, related_finding=RelatedFinding.model_validate(finding),
            priority=decision.priority if decision else priority,
            explanation=finding["explanation"], suggested_remediation=finding["remediation"],
            estimated_difficulty=decision.difficulty if decision else ("moderate" if finding["category"] in {"syntax", "complexity", "code_quality"} else "easy"),
            expected_benefit=BENEFITS.get(finding["category"], "Address the reported static finding; verify the outcome manually."),
            affected_files=[finding["file"]] if finding["file"] else [], source="ai" if decision else "rule_based",
        ))
    recommendations.sort(key=lambda item: ({"high": 0, "medium": 1, "low": 2}[item.priority], item.finding_index))
    sources = {item.source for item in recommendations}
    return PlanContent(source="mixed" if len(sources) > 1 else "ai" if sources == {"ai"} else "rule_based", model=status.model if decisions else None, note=note, recommendations=recommendations)
