import logging
import json
from typing import Optional, Dict, Any, List
import openai
from openai import OpenAI
import base64
from io import BytesIO
from PIL import Image

from config.settings import settings
from core.models import AnalysisResult, DiffType, SeverityLevel, VisualDiff
from utils.logger import setup_logger

logger = setup_logger(__name__)

class ReasoningAgent:
    """AI推理Agent"""
    
    def __init__(self):
        self.client = OpenAI(api_key=settings.OPENAI_API_KEY)
        self.model = settings.LLM_MODEL
    
    async def analyze_diff(
        self, 
        visual_diff: VisualDiff,
        page_info: Optional[Dict[str, Any]] = None
    ) -> AnalysisResult:
        """分析差异是否为bug"""
        
        try:
            # 读取图片
            baseline_img = Image.open(visual_diff.baseline_path)
            current_img = Image.open(visual_diff.current_path)
            diff_img = Image.open(visual_diff.diff_path) if visual_diff.diff_path.exists() else None
            
            # 准备系统提示词
            system_prompt = self._create_system_prompt()
            
            # 准备用户提示词
            user_prompt = self._create_user_prompt(visual_diff, page_info)
            
            # 准备图片
            images = []
            if baseline_img:
                images.append(self._image_to_base64(baseline_img, "baseline"))
            if current_img:
                images.append(self._image_to_base64(current_img, "current"))
            if diff_img:
                images.append(self._image_to_base64(diff_img, "diff"))
            
            # 调用AI模型
            response = await self._call_llm(system_prompt, user_prompt, images)
            
            # 解析响应
            analysis_result = self._parse_response(response, visual_diff)
            
            logger.info(f"AI analysis completed: is_bug={analysis_result.is_bug}, "
                       f"severity={analysis_result.severity}")
            
            return analysis_result
            
        except Exception as e:
            logger.error(f"AI analysis failed: {str(e)}")
            # 返回默认结果
            return AnalysisResult(
                is_bug=True,
                diff_type=DiffType.UNKNOWN,
                severity=SeverityLevel.MEDIUM,
                confidence=0.5,
                reasoning=f"Analysis failed: {str(e)}",
                affected_components=["unknown"]
            )
    
    def _create_system_prompt(self) -> str:
        """创建系统提示词"""
        return """你是一个专业的UI测试专家，负责分析网页截图差异，判断是否是bug。
        
        你需要分析两张网页截图（baseline和current）以及它们的差异图(diff)，然后判断：
        1. 这是否是一个bug
        2. 如果是bug，严重程度如何
        3. 差异类型是什么
        4. 哪些组件可能受到影响
        5. 可能的原因和建议
        
        请基于以下原则判断：
        - 布局错乱、元素重叠、文字截断是bug
        - 颜色轻微变化可能是设计调整
        - 内容增加通常是功能更新
        - 元素缺失可能是bug
        - 响应式布局在不同尺寸下的变化是正常的
        
        返回JSON格式的结果。"""
    
    def _create_user_prompt(self, visual_diff: VisualDiff, page_info: Optional[Dict]) -> str:
        """创建用户提示词"""
        prompt = f"""请分析以下网页截图差异：
        
        页面URL: {visual_diff.url}
        差异度: {visual_diff.diff_percentage:.2f}%
        差异像素数: {visual_diff.diff_pixels}
        
        图片说明：
        1. baseline.png - 基准截图（正常状态）
        2. current.png - 当前截图（测试状态）
        3. diff.png - 差异图（红色框出差异区域）
        
        额外信息：
        {json.dumps(page_info, indent=2) if page_info else '无额外信息'}
        
        请分析：
        1. 这是否是一个bug？为什么？
        2. 如果是bug，严重程度如何（critical/high/medium/low/info）？
        3. 差异类型是什么（layout_shift/color_change/text_change/element_missing/element_added/style_change）？
        4. 哪些UI组件可能受影响？
        5. 可能的原因是什么？是代码bug还是设计变更？
        6. 修复建议是什么？
        
        请以JSON格式返回，包含以下字段：
        - is_bug: boolean
        - diff_type: string
        - severity: string
        - confidence: float (0-1)
        - reasoning: string
        - affected_components: list
        - suggestions: string
        - is_design_change: boolean"""
        
        return prompt
    
    def _image_to_base64(self, img: Image.Image, role: str = "user") -> Dict[str, str]:
        """将图片转换为base64"""
        buffered = BytesIO()
        img.save(buffered, format="PNG")
        img_str = base64.b64encode(buffered.getvalue()).decode()
        
        return {
            "type": "image_url",
            "image_url": {
                "url": f"data:image/png;base64,{img_str}",
                "detail": "high"
            }
        }
    
    async def _call_llm(
        self, 
        system_prompt: str, 
        user_prompt: str, 
        images: List[Dict]
    ) -> str:
        """调用大语言模型"""
        
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": []}
        ]
        
        # 添加文本
        messages[1]["content"].append({
            "type": "text",
            "text": user_prompt
        })
        
        # 添加图片
        for image in images:
            messages[1]["content"].append(image)
        
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=settings.LLM_TEMPERATURE,
                max_tokens=settings.LLM_MAX_TOKENS,
                response_format={"type": "json_object"}
            )
            
            return response.choices[0].message.content
            
        except Exception as e:
            logger.error(f"LLM call failed: {str(e)}")
            raise
    
    def _parse_response(self, response: str, visual_diff: VisualDiff) -> AnalysisResult:
        """解析AI响应"""
        try:
            data = json.loads(response)
            
            return AnalysisResult(
                is_bug=data.get("is_bug", True),
                diff_type=DiffType(data.get("diff_type", "unknown")),
                severity=SeverityLevel(data.get("severity", "medium")),
                confidence=data.get("confidence", 0.5),
                reasoning=data.get("reasoning", "No reasoning provided"),
                affected_components=data.get("affected_components", []),
                suggestions=data.get("suggestions"),
                is_design_change=data.get("is_design_change", False)
            )
            
        except (json.JSONDecodeError, ValueError) as e:
            logger.warning(f"Failed to parse AI response: {str(e)}, response: {response}")
            
            # 尝试从文本中提取信息
            is_bug = "not a bug" not in response.lower()
            severity = self._extract_severity_from_text(response)
            
            return AnalysisResult(
                is_bug=is_bug,
                diff_type=DiffType.UNKNOWN,
                severity=severity,
                confidence=0.3,
                reasoning=f"Auto-parsed: {response[:200]}...",
                affected_components=["unknown"]
            )
    
    def _extract_severity_from_text(self, text: str) -> SeverityLevel:
        """从文本中提取严重程度"""
        text_lower = text.lower()
        
        if "critical" in text_lower or "崩溃" in text_lower or "不可用" in text_lower:
            return SeverityLevel.CRITICAL
        elif "high" in text_lower or "严重" in text_lower or "主要" in text_lower:
            return SeverityLevel.HIGH
        elif "medium" in text_lower or "中等" in text_lower:
            return SeverityLevel.MEDIUM
        elif "low" in text_lower or "轻微" in text_lower or "细微" in text_lower:
            return SeverityLevel.LOW
        else:
            return SeverityLevel.INFO