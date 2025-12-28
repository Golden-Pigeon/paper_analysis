import re
from typing import List, Dict, Any, Set

NUMBER_RE = re.compile(r"(?<!\w)(-?\d+(\.\d+)?)(?!\w)")

def extract_numbers(text: str) -> List[float]:
    nums = []
    for m in NUMBER_RE.finditer(text):
        try:
            nums.append(float(m.group(1)))
        except:
            pass
    return nums

def check_numbers_in_evidence(report_text: str, evidence_numbers: Set[float], tol: float = 1e-3) -> Dict[str, Any]:
    mentioned = extract_numbers(report_text)
    missing = []
    for x in mentioned:
        ok = any(abs(x - e) <= tol for e in evidence_numbers)
        if not ok:
            missing.append(x)
    return {"mentioned": mentioned, "missing_not_in_evidence": missing}

def build_evidence_numbers(results: List[float], derived: List[float]) -> Set[float]:
    s = set()
    for v in results + derived:
        s.add(round(float(v), 4))
    return s