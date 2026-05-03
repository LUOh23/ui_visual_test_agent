import asyncio
import logging
from typing import List, Dict, Any, Optional
from datetime import datetime
import schedule
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from config.settings import settings
from core.models import ScreenshotRequest, VisualDiff, BugReport
from agents.screenshot_agent import ScreenshotAgent
from agents.diff_agent import DiffAgent
from agents.reasoning_agent import ReasoningAgent
from agents.git_analyzer_agent import GitAnalyzerAgent
from agents.bug_reporter_agent import BugReporterAgent
from utils.logger import setup_logger
from services.storage_service import StorageService
from services.notification_service import NotificationService

logger = setup_logger(__name__)

class UI_Test_Orchestrator:
    """UI测试协调器"""
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.screenshot_agent = ScreenshotAgent()
        self.diff_agent = DiffAgent()
        self.reasoning_agent = ReasoningAgent()
        self.git_analyzer = GitAnalyzerAgent(
            self.config.get('repo_path')
        )
        self.bug_reporter = BugReporterAgent()
        self.storage = StorageService()
        self.notifier = NotificationService()
        
        # 执行器
        self.executor = ThreadPoolExecutor(max_workers=5)
        
        # 统计数据
        self.stats = {
            'total_tests': 0,
            'bugs_found': 0,
            'false_positives': 0,
            'design_changes': 0,
            'last_run': None
        }
    
    async def test_url(self, url: str, save_baseline: bool = False) -> Optional[BugReport]:
        """测试单个URL"""
        
        logger.info(f"Testing URL: {url}")
        
        try:
            # 1. 截图
            screenshot_request = ScreenshotRequest(url=url)
            current_screenshot = await self.screenshot_agent.capture_screenshot(screenshot_request)
            
            if not current_screenshot:
                logger.error(f"Failed to capture screenshot for {url}")
                return None
            
            # 2. 获取基线截图
            baseline_screenshot = self.screenshot_agent.get_baseline_screenshot(url)
            
            # 如果是第一次测试或需要更新基线
            if not baseline_screenshot or save_baseline:
                self.screenshot_agent.save_as_baseline(current_screenshot, url)
                logger.info(f"Baseline saved/updated for {url}")
                return None
            
            # 3. 计算差异
            visual_diff = self.diff_agent.calculate_diff(
                baseline_screenshot, 
                current_screenshot, 
                url
            )
            
            if not visual_diff or visual_diff.diff_percentage < settings.DIFF_THRESHOLD:
                logger.info(f"No significant diff found for {url}: {visual_diff.diff_percentage if visual_diff else 0:.2f}%")
                return None
            
            # 4. AI分析
            analysis_result = await self.reasoning_agent.analyze_diff(visual_diff)
            
            # 如果不是bug，更新基线
            if not analysis_result.is_bug or analysis_result.is_design_change:
                if analysis_result.is_design_change:
                    logger.info(f"Design change detected for {url}, updating baseline")
                    self.stats['design_changes'] += 1
                else:
                    logger.info(f"False positive for {url}")
                    self.stats['false_positives'] += 1
                
                self.screenshot_agent.save_as_baseline(current_screenshot, url)
                return None
            
            # 5. Git分析
            suspect_commit = self.git_analyzer.find_suspect_commit(
                visual_diff, 
                analysis_result,
                lookback_days=7
            )
            
            # 6. 创建Bug报告
            bug_report = self.bug_reporter.create_bug_report(
                visual_diff=visual_diff,
                analysis_result=analysis_result,
                suspect_commit=suspect_commit,
                additional_info={
                    'viewport': f"{settings.VIEWPORT_WIDTH}x{settings.VIEWPORT_HEIGHT}",
                    'browser': settings.BROWSER
                }
            )
            
            # 更新统计
            self.stats['bugs_found'] += 1
            self.stats['total_tests'] += 1
            
            logger.info(f"Bug found and reported: {bug_report.id}")
            return bug_report
            
        except Exception as e:
            logger.error(f"Error testing {url}: {str(e)}")
            return None
    
    async def test_urls(self, urls: List[str], save_baseline: bool = False) -> List[BugReport]:
        """测试多个URL"""
        
        logger.info(f"Starting batch test for {len(urls)} URLs")
        
        bug_reports = []
        tasks = []
        
        # 创建任务
        for url in urls:
            task = asyncio.create_task(self.test_url(url, save_baseline))
            tasks.append((url, task))
        
        # 等待所有任务完成
        for url, task in tasks:
            try:
                bug_report = await task
                if bug_report:
                    bug_reports.append(bug_report)
            except Exception as e:
                logger.error(f"Task failed for {url}: {str(e)}")
        
        # 输出统计
        self._print_stats(len(urls), len(bug_reports))
        
        return bug_reports
    
    def _print_stats(self, total_urls: int, bugs_found: int):
        """输出统计信息"""
        logger.info("=" * 50)
        logger.info("测试完成统计:")
        logger.info(f"总URL数: {total_urls}")
        logger.info(f"发现Bug数: {bugs_found}")
        logger.info(f"设计变更数: {self.stats['design_changes']}")
        logger.info(f"误报数: {self.stats['false_positives']}")
        logger.info(f"成功率: {(total_urls - (bugs_found + self.stats['design_changes'] + self.stats['false_positives'])) / total_urls * 100:.1f}%")
        logger.info("=" * 50)
    
    def run_scheduled_test(self, urls: List[str], interval_minutes: int = None):
        """运行定时测试"""
        interval = interval_minutes or settings.SCHEDULE_INTERVAL_MINUTES
        
        logger.info(f"Scheduled test started. Will run every {interval} minutes.")
        
        def test_job():
            asyncio.run(self.test_urls(urls))
        
        # 立即运行一次
        test_job()
        
        # 设置定时任务
        schedule.every(interval).minutes.do(test_job)
        
        # 保持运行
        while True:
            schedule.run_pending()
            time.sleep(1)
    
    def get_test_history(self, days: int = 7) -> List[Dict[str, Any]]:
        """获取测试历史"""
        return self.storage.get_test_history(days)
    
    def get_bug_summary(self, days: int = 7) -> Dict[str, Any]:
        """获取Bug摘要"""
        history = self.get_test_history(days)
        
        summary = {
            'total_tests': len(history),
            'bugs_found': sum(1 for h in history if h.get('bug_reported')),
            'by_severity': {},
            'by_type': {},
            'trend': []
        }
        
        for record in history:
            if record.get('bug_report'):
                bug_type = record['bug_report'].get('diff_type', 'unknown')
                severity = record['bug_report'].get('severity', 'unknown')
                
                summary['by_type'][bug_type] = summary['by_type'].get(bug_type, 0) + 1
                summary['by_severity'][severity] = summary['by_severity'].get(severity, 0) + 1
        
        return summary