import logging
from pathlib import Path
from typing import Optional, Tuple, Dict, Any
import numpy as np
from PIL import Image, ImageChops, ImageDraw
import cv2
import imutils
from skimage.metrics import structural_similarity as ssim

from config.settings import settings
from core.models import VisualDiff, DiffType
from utils.logger import setup_logger
from utils.image_utils import ImageProcessor

logger = setup_logger(__name__)

class DiffAgent:
    """视觉差异检测Agent"""
    
    def __init__(self):
        self.image_processor = ImageProcessor()
        self.diff_dir = settings.DIFF_DIR
        self.diff_dir.mkdir(parents=True, exist_ok=True)
    
    def calculate_diff(
        self, 
        baseline_path: Path, 
        current_path: Path,
        url: str
    ) -> Optional[VisualDiff]:
        """计算两张图片的差异"""
        
        if not baseline_path.exists():
            logger.warning(f"Baseline not found: {baseline_path}")
            return None
        
        if not current_path.exists():
            logger.warning(f"Current screenshot not found: {current_path}")
            return None
        
        try:
            # 加载图片
            baseline_img = Image.open(baseline_path)
            current_img = Image.open(current_path)
            
            # 确保图片尺寸一致
            if baseline_img.size != current_img.size:
                logger.info("Resizing images to match dimensions")
                current_img = current_img.resize(baseline_img.size)
            
            # 转换为numpy数组用于OpenCV
            baseline_np = np.array(baseline_img.convert('RGB'))
            current_np = np.array(current_img.convert('RGB'))
            
            # 计算多种差异
            pixel_diff = self._calculate_pixel_diff(baseline_np, current_np)
            structural_diff = self._calculate_structural_diff(baseline_np, current_np)
            color_diff = self._calculate_color_diff(baseline_np, current_np)
            
            # 计算总体差异百分比
            total_diff = self._calculate_total_diff(pixel_diff, structural_diff, color_diff)
            
            # 生成差异图片
            diff_path = self._generate_diff_image(
                baseline_path, 
                current_path, 
                url,
                baseline_np, 
                current_np
            )
            
            # 分析差异类型
            diff_type = self._analyze_diff_type(
                pixel_diff, 
                structural_diff, 
                color_diff
            )
            
            visual_diff = VisualDiff(
                url=url,
                baseline_path=baseline_path,
                current_path=current_path,
                diff_path=diff_path,
                diff_percentage=total_diff * 100,  # 转换为百分比
                diff_pixels=int(pixel_diff['diff_pixels']),
                diff_image=diff_path.read_bytes() if diff_path.exists() else None
            )
            
            logger.info(f"Visual diff calculated: {total_diff:.2%}")
            return visual_diff
            
        except Exception as e:
            logger.error(f"Failed to calculate diff: {str(e)}")
            return None
    
    def _calculate_pixel_diff(self, img1: np.ndarray, img2: np.ndarray) -> Dict[str, Any]:
        """计算像素级差异"""
        # 转换为灰度图
        gray1 = cv2.cvtColor(img1, cv2.COLOR_RGB2GRAY)
        gray2 = cv2.cvtColor(img2, cv2.COLOR_RGB2GRAY)
        
        # 计算绝对差异
        diff = cv2.absdiff(gray1, gray2)
        
        # 应用阈值
        _, thresh = cv2.threshold(diff, 30, 255, cv2.THRESH_BINARY)
        
        # 找到差异区域
        diff_pixels = np.sum(thresh > 0)
        total_pixels = gray1.size
        
        return {
            'diff_pixels': diff_pixels,
            'diff_percentage': diff_pixels / total_pixels,
            'diff_image': thresh
        }
    
    def _calculate_structural_diff(self, img1: np.ndarray, img2: np.ndarray) -> Dict[str, Any]:
        """计算结构相似性差异"""
        # 转换为灰度图
        gray1 = cv2.cvtColor(img1, cv2.COLOR_RGB2GRAY)
        gray2 = cv2.cvtColor(img2, cv2.COLOR_RGB2GRAY)
        
        # 计算SSIM
        score, diff = ssim(gray1, gray2, full=True)
        diff = (diff * 255).astype("uint8")
        
        # 阈值处理
        _, thresh = cv2.threshold(diff, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
        
        return {
            'ssim_score': score,
            'diff_image': thresh
        }
    
    def _calculate_color_diff(self, img1: np.ndarray, img2: np.ndarray) -> Dict[str, Any]:
        """计算颜色差异"""
        # 计算每个通道的差异
        channels = ('b', 'g', 'r')
        color_diff = {}
        
        for i, col in enumerate(channels):
            hist1 = cv2.calcHist([img1], [i], None, [256], [0, 256])
            hist2 = cv2.calcHist([img2], [i], None, [256], [0, 256])
            
            # 计算直方图相关性
            correlation = cv2.compareHist(hist1, hist2, cv2.HISTCMP_CORREL)
            color_diff[col] = 1 - correlation  # 差异度
        
        avg_color_diff = np.mean(list(color_diff.values()))
        
        return {
            'channel_diffs': color_diff,
            'avg_color_diff': avg_color_diff
        }
    
    def _calculate_total_diff(self, pixel_diff: Dict, structural_diff: Dict, color_diff: Dict) -> float:
        """计算总体差异度"""
        # 加权计算
        weights = {
            'pixel': 0.4,
            'structural': 0.4,
            'color': 0.2
        }
        
        total = (
            pixel_diff['diff_percentage'] * weights['pixel'] +
            (1 - structural_diff['ssim_score']) * weights['structural'] +
            color_diff['avg_color_diff'] * weights['color']
        )
        
        return min(total, 1.0)  # 确保不超过1
    
    def _generate_diff_image(
        self, 
        baseline_path: Path, 
        current_path: Path,
        url: str,
        img1: np.ndarray, 
        img2: np.ndarray
    ) -> Path:
        """生成差异图片"""
        # 创建差异可视化
        diff = cv2.absdiff(img1, img2)
        diff_gray = cv2.cvtColor(diff, cv2.COLOR_RGB2GRAY)
        
        # 阈值处理
        _, thresh = cv2.threshold(diff_gray, 30, 255, cv2.THRESH_BINARY)
        
        # 找到轮廓
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        # 在原图上绘制轮廓
        result_img = img2.copy()
        cv2.drawContours(result_img, contours, -1, (0, 0, 255), 2)  # 红色轮廓
        
        # 保存差异图片
        diff_filename = f"diff_{baseline_path.stem}_{current_path.stem}.png"
        diff_path = self.diff_dir / diff_filename
        
        cv2.imwrite(str(diff_path), cv2.cvtColor(result_img, cv2.COLOR_RGB2BGR))
        
        return diff_path
    
    def _analyze_diff_type(
        self, 
        pixel_diff: Dict, 
        structural_diff: Dict, 
        color_diff: Dict
    ) -> DiffType:
        """分析差异类型"""
        # 根据各种差异的特征来确定类型
        if pixel_diff['diff_percentage'] > 0.3:  # 大量像素变化
            if structural_diff['ssim_score'] < 0.7:  # 结构变化大
                return DiffType.LAYOUT_SHIFT
            else:
                return DiffType.COLOR_CHANGE
        elif color_diff['avg_color_diff'] > 0.5:  # 颜色变化显著
            return DiffType.COLOR_CHANGE
        elif structural_diff['ssim_score'] < 0.8:  # 结构相似性较低
            return DiffType.STYLE_CHANGE
        else:
            return DiffType.UNKNOWN