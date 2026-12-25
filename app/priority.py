"""Conservative, local text rules for explaining automatic ticket priority."""
import re

_CRITICAL_PATTERNS = (
    (re.compile(r"\b(data breach|security breach|ransomware|account compromised)\b", re.IGNORECASE),
     "The description reports a suspected security or data incident."),
    (re.compile(r"\b(fire|smoke|electrocution|electric shock|serious injury|medical emergency)\b", re.IGNORECASE),
     "The description reports an immediate safety or emergency risk."),
    (re.compile(r"\b(company[- ]wide|programme[- ]wide|all (users|employees|staff|programmes))\b", re.IGNORECASE),
     "The description indicates a broad company or programme outage."),
    (re.compile(r"\b(complete outage|system[- ]wide outage|entire (system|programme) (is )?down)\b", re.IGNORECASE),
     "The description indicates a complete service outage."),
)
_HIGH_PATTERNS = (
    (re.compile(r"\b(team|department|class|batch)\s+(is )?(blocked|unable to work)\b", re.IGNORECASE),
     "The description indicates a team or department is blocked."),
    (re.compile(r"\b(work stoppage|business critical|urgent outage|service unavailable)\b", re.IGNORECASE),
     "The description indicates a significant service disruption."),
    (re.compile(r"\b(multiple users|several users|many users|most users)\b", re.IGNORECASE),
     "The description indicates multiple users are affected."),
)
_LOW_PATTERNS = (
    (re.compile(r"\b(cosmetic|minor typo|feature request|how do i|when convenient)\b", re.IGNORECASE),
     "The description indicates a non-blocking or informational request."),
)


def classify_priority(title: str, description: str) -> dict[str, str]:
    """Return a rule-based priority and a human-readable reason; never calls AI."""
    text = f"{title}\n{description}"
    for pattern, reason in _CRITICAL_PATTERNS:
        if pattern.search(text):
            return {"priority": "critical", "reason": reason}
    for pattern, reason in _HIGH_PATTERNS:
        if pattern.search(text):
            return {"priority": "high", "reason": reason}
    for pattern, reason in _LOW_PATTERNS:
        if pattern.search(text):
            return {"priority": "low", "reason": reason}
    return {
        "priority": "normal",
        "reason": "No configured critical, high-impact, or low-urgency phrase was detected; manager review may change this.",
    }
