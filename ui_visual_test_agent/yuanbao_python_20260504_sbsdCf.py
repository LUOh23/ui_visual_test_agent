import asyncio
import logging
from pathlib import Path
from typing import Optional, Dict, Any
from playwright.async_api import async_playwright, Browser, Page
from datetime import datetime
import hashlib
from PIL import Image
import io

from config.settings import settings
from core.models import ScreenshotRequest
from utils.logger import setup_logger
from utils.browser_utils import BrowserManager

logger = setup_logger(__name__)

class ScreenshotAgent:
    """截图Agent"""
    
    def __init__(self):
        self.browser_manager = BrowserManager()
        self.screenshots_dir = settings.SCREENSHOTS_DIR
        self.baseline_dir = settings.BASELINE_DIR
        self.current_dir = settings.CURRENT_DIR
        
        # 创建目录
        for directory in [self.screenshots_dir, self.baseline_dir, self.current_dir]:
            directory.mkdir(parents=True, exist_ok=True)
    
    async def capture_screenshot(self, request: ScreenshotRequest) -> Path:
        """捕获页面截图"""
        screenshot_path = None
        browser = None
        
        try:
            # 生成文件名
            filename = self._generate_filename(request.url)
            screenshot_path = self.current_dir / f"{filename}.png"
            
            # 获取浏览器实例
            browser = await self.browser_manager.get_browser()
            context = await browser.new_context(
                viewport={'width': request.viewport_width, 'height': request.viewport_height}
            )
            
            page = await context.new_page()
            
            # 导航到页面
            logger.info(f"Navigating to {request.url}")
            await page.goto(request.url, wait_until='networkidle')
            
            # 等待特定元素（如果有）
            if request.wait_for_element:
                await page.wait_for_selector(request.wait_for_element, timeout=10000)
            
            # 额外等待时间
            if request.wait_time > 0:
                await page.wait_for_timeout(request.wait_time)
            
            # 截图
            logger.info(f"Capturing screenshot: {screenshot_path}")
            await page.screenshot(
                path=str(screenshot_path),
                full_page=request.full_page
            )
            
            await context.close()
            
            # 验证截图
            if self._validate_screenshot(screenshot_path):
                logger.info(f"Screenshot captured successfully: {screenshot_path}")
                return screenshot_path
            else:
                raise Exception("Screenshot validation failed")
                
        except Exception as e:
            logger.error(f"Failed to capture screenshot: {str(e)}")
            raise
        finally:
            if browser:
                await self.browser_manager.close_browser(browser)
    
    def _generate_filename(self, url: str) -> str:
        """生成文件名"""
        # 移除协议和特殊字符
        clean_url = url.replace('https://', '').replace('http://', '')
        clean_url = ''.join(c if c.isalnum() or c in ['.', '-', '_'] else '_' for c in clean_url)
        
        # 添加时间戳和哈希
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        url_hash = hashlib.md5(url.encode()).hexdigest()[:8]
        
        return f"{clean_url[:50]}_{timestamp}_{url_hash}"
    
    def _validate_screenshot(self, screenshot_path: Path) -> bool:
        """验证截图是否有效"""
        try:
            with Image.open(screenshot_path) as img:
                return img.size[0] > 0 and img.size[1] > 0
        except Exception as e:
            logger.error(f"Screenshot validation failed: {str(e)}")
            return False
    
    def get_baseline_screenshot(self, url: str) -> Optional[Path]:
        """获取基线截图"""
        # 查找最近的基线截图
        baseline_pattern = self._generate_filename(url).split('_')[0] + "*.png"
        baseline_files = list(self.baseline_dir.glob(baseline_pattern))
        
        if not baseline_files:
            return None
        
        # 返回最新的基线截图
        latest_baseline = max(baseline_files, key=lambda x: x.stat().st_mtime)
        return latest_baseline
    
    def save_as_baseline(self, screenshot_path: Path, url: str) -> Path:
        """保存为基线截图"""
        baseline_path = self.baseline_dir / screenshot_path.name
        baseline_path.write_bytes(screenshot_path.read_bytes())
        logger.info(f"Saved as baseline: {baseline_path}")
        return baseline_path
    
    async def batch_capture(self, urls: list, **kwargs) -> Dict[str, Path]:
        """批量截图"""
        results = {}
        
        for url in urls:
            try:
                request = ScreenshotRequest(url=url, **kwargs)
                screenshot_path = await self.capture_screenshot(request)
                results[url] = screenshot_path
            except Exception as e:
                logger.error(f"Failed to capture screenshot for {url}: {str(e)}")
                results[url] = None
        
        return results