from pydantic import BaseModel, Field
from typing import List, Optional, Literal, Dict

class ResultRow(BaseModel):
    method: str
    value: Optional[float] = None  # 主指标值（向后兼容）
    metrics: Optional[Dict[str, float]] = None  # 多指标时使用，如{"Accuracy":0.9,"F1":0.88}

class AblationRow(BaseModel):
    setting: str
    value: float

class ExperimentInput(BaseModel):
    task: str
    dataset: str
    metric: str  # 主指标（兼容旧逻辑）
    metrics: Optional[List[str]] = None  # 其他指标名称列表（可选）
    results: List[ResultRow]
    ablations: Optional[List[AblationRow]] = None
    notes: Optional[str] = None

class ChartSpec(BaseModel):
    chart_type: Literal["bar", "line"]
    title: str
    x_label: str
    y_label: str
    series_name: Optional[str] = None  # 单系列名称（向后兼容）
    x: List[str]
    y: Optional[List[float]] = None  # 单系列 y（向后兼容）
    y_multi: Optional[List[List[float]]] = None  # 多系列 y，长度与 series_names 对齐
    series_names: Optional[List[str]] = None  # 多系列名称
    filename: str
    source_table: Optional[str] = None

class Claim(BaseModel):
    claim_type: Literal["best_method", "improvement", "ablation_key"]
    text: str
    numbers_used: List[float] = Field(default_factory=list)

class Plan(BaseModel):
    charts: List[ChartSpec]
    claims: List[Claim]
    table_caption: str
    figure_captions: List[str]