from datetime import datetime
from typing import Optional, List, Dict, Any, Tuple
from enum import Enum
from pydantic import BaseModel, Field
from dataclasses import dataclass
from pathlib import Path

class DiffType(str, Enum):
    """差异类型枚举"""
    LAYOUT_SHIFT = "layout_shift"
    COLOR_CHANGE = "color_change"
    TEXT_CHANGE = "text_change"
    ELEMENT_MISSING = "element_missing"
    ELEMENT_ADDED = "element_added"
    STYLE_CHANGE = "style_change"
    UNKNOWN = "unknown"

class SeverityLevel(str, Enum):
    """严重程度枚举"""
    CRITICAL = "critical"     # 页面崩溃，功能不可用
    HIGH = "high"            # 主要功能受影响
    MEDIUM = "medium"        # 样式问题，但功能正常
    LOW = "low"             # 细微的视觉差异
    INFO = "info"           # 预期内的变更

class AnalysisResult(BaseModel):
    """AI分析结果"""
    is_bug: bool = Field(..., description="是否为bug")
    diff_type: DiffType = Field(..., description="差异类型")
    severity: SeverityLevel = Field(..., description="严重程度")
    confidence: float = Field(..., ge=0, le=1, description="置信度")
    reasoning: str = Field(..., description="推理过程")
    affected_components: List[str] = Field(default_factory=list, description="受影响的组件")
    suggestions: Optional[str] = Field(None, description="修复建议")
    is_design_change: bool = Field(False, description="是否为设计变更")

@dataclass
class VisualDiff:
    """视觉差异数据类"""
    url: str
    baseline_path: Path
    current_path: Path
    diff_path: Path
    diff_percentage: float
    diff_pixels: int
    diff_image: Optional[bytes] = None
    
class ScreenshotRequest(BaseModel):
    """截图请求"""
    url: str
    viewport_width: int = 1920
    viewport_height: int = 1080
    wait_for_element: Optional[str] = None
    wait_time: int = 3000
    full_page: bool = True
    
class BugReport(BaseModel):
    """Bug报告"""
    id: str
    title: str
    description: str
    url: str
    severity: SeverityLevel
    diff_type: DiffType
    diff_percentage: float
    steps_to_reproduce: List[str]
    expected_result: str
    actual_result: str
    screenshots: Dict[str, str]  # baseline, current, diff
    affected_components: List[str]
    suspected_commit: Optional[str] = None
    assigned_to: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = Field(default_factory=dict)