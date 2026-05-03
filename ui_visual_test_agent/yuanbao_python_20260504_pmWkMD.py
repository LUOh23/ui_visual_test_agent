import logging
from typing import Optional, Dict, Any, List
from datetime import datetime
import uuid
import requests
from jira import JIRA
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from config.settings import settings
from core.models import BugReport, VisualDiff, AnalysisResult, SeverityLevel
from utils.logger import setup_logger
from services.storage_service import StorageService

logger = setup_logger(__name__)

class BugReporterAgent:
    """Bug报告Agent"""
    
    def __init__(self):
        self.storage = StorageService()
        self.jira_client = None
        self.slack_client = None
        
        # 初始化Jira客户端
        if all([settings.JIRA_URL, settings.JIRA_USERNAME, settings.JIRA_TOKEN]):
            try:
                self.jira_client = JIRA(
                    server=settings.JIRA_URL,
                    basic_auth=(settings.JIRA_USERNAME, settings.JIRA_TOKEN)
                )
                logger.info("Jira client initialized")
            except Exception as e:
                logger.error(f"Failed to initialize Jira client: {str(e)}")
        
        # 初始化Slack客户端
        if settings.SLACK_BOT_TOKEN:
            try:
                self.slack_client = WebClient(token=settings.SLACK_BOT_TOKEN)
                logger.info("Slack client initialized")
            except Exception as e:
                logger.error(f"Failed to initialize Slack client: {str(e)}")
    
    def create_bug_report(
        self,
        visual_diff: VisualDiff,
        analysis_result: AnalysisResult,
        suspect_commit: Optional[Dict[str, Any]] = None,
        additional_info: Optional[Dict[str, Any]] = None
    ) -> BugReport:
        """创建Bug报告"""
        
        # 生成唯一ID
        bug_id = f"UI-BUG-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"
        
        # 生成标题
        title = self._generate_title(visual_diff, analysis_result)
        
        # 生成描述
        description = self._generate_description(
            visual_diff, 
            analysis_result, 
            suspect_commit,
            additional_info
        )
        
        # 复现步骤
        steps_to_reproduce = [
            f"1. 访问页面: {visual_diff.url}",
            f"2. 使用分辨率: {settings.VIEWPORT_WIDTH}x{settings.VIEWPORT_HEIGHT}",
            "3. 观察差异区域（在差异图中用红色标出）"
        ]
        
        # 创建Bug报告对象
        bug_report = BugReport(
            id=bug_id,
            title=title,
            description=description,
            url=visual_diff.url,
            severity=analysis_result.severity,
            diff_type=analysis_result.diff_type,
            diff_percentage=visual_diff.diff_percentage,
            steps_to_reproduce=steps_to_reproduce,
            expected_result="页面显示应与基线截图一致",
            actual_result=f"检测到视觉差异：{analysis_result.diff_type.value}，差异度{visual_diff.diff_percentage:.2f}%",
            screenshots={
                "baseline": str(visual_diff.baseline_path),
                "current": str(visual_diff.current_path),
                "diff": str(visual_diff.diff_path)
            },
            affected_components=analysis_result.affected_components,
            suspected_commit=suspect_commit.get('hash') if suspect_commit else None,
            assigned_to=self._determine_assignee(suspect_commit, analysis_result),
            metadata={
                "analysis_confidence": analysis_result.confidence,
                "timestamp": datetime.now().isoformat(),
                "additional_info": additional_info or {}
            }
        )
        
        # 存储报告
        self.storage.save_bug_report(bug_report)
        
        # 发送通知
        self._send_notifications(bug_report)
        
        # 创建Jira工单（如果配置了）
        if self.jira_client and analysis_result.severity in [SeverityLevel.CRITICAL, SeverityLevel.HIGH, SeverityLevel.MEDIUM]:
            jira_issue = self._create_jira_issue(bug_report)
            if jira_issue:
                bug_report.metadata["jira_issue"] = jira_issue.key
                logger.info(f"Jira issue created: {jira_issue.key}")
        
        logger.info(f"Bug report created: {bug_id}")
        return bug_report
    
    def _generate_title(
        self, 
        visual_diff: VisualDiff, 
        analysis_result: AnalysisResult
    ) -> str:
        """生成Bug标题"""
        url_parts = visual_diff.url.split('/')
        page_name = url_parts[-1] if url_parts[-1] else url_parts[-2]
        
        title = f"[UI Regression] {page_name}: {analysis_result.diff_type.value.replace('_', ' ').title()}"
        
        if analysis_result.severity == SeverityLevel.CRITICAL:
            title = f"[CRITICAL] {title}"
        elif analysis_result.severity == SeverityLevel.HIGH:
            title = f"[HIGH] {title}"
        
        return title
    
    def _generate_description(
        self,
        visual_diff: VisualDiff,
        analysis_result: AnalysisResult,
        suspect_commit: Optional[Dict[str, Any]],
        additional_info: Optional[Dict[str, Any]]
    ) -> str:
        """生成Bug描述"""
        
        description = f"""## UI视觉回归Bug报告
        
### 基本信息
- **Bug ID**: {visual_diff.url}
- **页面URL**: {visual_diff.url}
- **检测时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
- **差异类型**: {analysis_result.diff_type.value}
- **严重程度**: {analysis_result.severity.value}
- **置信度**: {analysis_result.confidence:.2%}
- **差异度**: {visual_diff.diff_percentage:.2f}%

### 分析结果
**是否Bug**: {'是' if analysis_result.is_bug else '否'}
**是否为设计变更**: {'是' if analysis_result.is_design_change else '否'}

**推理分析**:
{analysis_result.reasoning}

**受影响组件**:
{chr(10).join(f'- {comp}' for comp in analysis_result.affected_components)}

### 技术信息
**截图对比**:
- 基线截图: {visual_diff.baseline_path.name}
- 当前截图: {visual_diff.current_path.name}
- 差异截图: {visual_diff.diff_path.name if visual_diff.diff_path else 'N/A'}

**浏览器环境**:
- 分辨率: {settings.VIEWPORT_WIDTH}x{settings.VIEWPORT_HEIGHT}
- 浏览器: {settings.BROWSER}
"""
        
        if suspect_commit:
            description += f"""
**可疑提交**:
- 提交哈希: {suspect_commit.get('hash', 'N/A')[:8]}
- 作者: {suspect_commit.get('author', 'N/A')}
- 时间: {suspect_commit.get('date', 'N/A')}
- 提交信息: {suspect_commit.get('message', 'N/A')}
"""
        
        if analysis_result.suggestions:
            description += f"""
**修复建议**:
{analysis_result.suggestions}
"""
        
        if additional_info:
            description += f"""
**额外信息**:
{chr(10).join(f'- {k}: {v}' for k, v in additional_info.items())}
"""
        
        return description
    
    def _determine_assignee(
        self, 
        suspect_commit: Optional[Dict[str, Any]], 
        analysis_result: AnalysisResult
    ) -> Optional[str]:
        """确定负责人"""
        
        # 如果有可疑提交，指派给提交者
        if suspect_commit and 'email' in suspect_commit:
            return suspect_commit['email']
        
        # 根据组件类型指派
        if analysis_result.affected_components:
            components = ' '.join(analysis_result.affected_components).lower()
            
            if any(css in components for css in ['css', 'style', 'layout']):
                return "frontend-team@example.com"
            elif any(js in components for js in ['js', 'component', 'react', 'vue']):
                return "frontend-team@example.com"
        
        return None
    
    def _send_notifications(self, bug_report: BugReport):
        """发送通知"""
        
        # 发送Slack通知
        if self.slack_client and settings.SLACK_CHANNEL:
            self._send_slack_notification(bug_report)
        
        # 发送Teams通知
        if settings.TEAMS_WEBHOOK_URL:
            self._send_teams_notification(bug_report)
        
        # 发送邮件通知（对于严重bug）
        if bug_report.severity in [SeverityLevel.CRITICAL, SeverityLevel.HIGH]:
            self._send_email_notification(bug_report)
    
    def _send_slack_notification(self, bug_report: BugReport):
        """发送Slack通知"""
        try:
            # 构建消息
            message = {
                "blocks": [
                    {
                        "type": "header",
                        "text": {
                            "type": "plain_text",
                            "text": f"🚨 UI视觉回归Bug检测到: {bug_report.severity.value.upper()}"
                        }
                    },
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": f"*{bug_report.title}*\n{bug_report.url}"
                        }
                    },
                    {
                        "type": "section",
                        "fields": [
                            {
                                "type": "mrkdwn",
                                "text": f"*类型:*\n{bug_report.diff_type.value}"
                            },
                            {
                                "type": "mrkdwn",
                                "text": f"*差异度:*\n{bug_report.diff_percentage:.2f}%"
                            }
                        ]
                    }
                ]
            }
            
            # 添加快捷操作
            if bug_report.screenshots.get('diff'):
                message["blocks"].append({
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {
                                "type": "plain_text",
                                "text": "查看差异图"
                            },
                            "url": f"file://{bug_report.screenshots['diff']}"
                        }
                    ]
                })
            
            # 发送消息
            self.slack_client.chat_postMessage(
                channel=settings.SLACK_CHANNEL,
                blocks=message["blocks"]
            )
            
            logger.info(f"Slack notification sent for bug {bug_report.id}")
            
        except SlackApiError as e:
            logger.error(f"Failed to send Slack notification: {str(e)}")
        except Exception as e:
            logger.error(f"Error sending Slack notification: {str(e)}")
    
    def _send_teams_notification(self, bug_report: BugReport):
        """发送Teams通知"""
        try:
            card = {
                "@type": "MessageCard",
                "@context": "http://schema.org/extensions",
                "themeColor": "FF0000" if bug_report.severity == SeverityLevel.CRITICAL else "FFA500",
                "summary": bug_report.title,
                "sections": [{
                    "activityTitle": bug_report.title,
                    "activitySubtitle": f"URL: {bug_report.url}",
                    "facts": [
                        {
                            "name": "严重程度",
                            "value": bug_report.severity.value
                        },
                        {
                            "name": "差异类型",
                            "value": bug_report.diff_type.value
                        },
                        {
                            "name": "差异度",
                            "value": f"{bug_report.diff_percentage:.2f}%"
                        }
                    ],
                    "markdown": True
                }]
            }
            
            requests.post(settings.TEAMS_WEBHOOK_URL, json=card, timeout=10)
            logger.info(f"Teams notification sent for bug {bug_report.id}")
            
        except Exception as e:
            logger.error(f"Failed to send Teams notification: {str(e)}")
    
    def _send_email_notification(self, bug_report: BugReport):
        """发送邮件通知"""
        # TODO: 实现邮件通知
        pass
    
    def _create_jira_issue(self, bug_report: BugReport) -> Optional[Any]:
        """创建Jira工单"""
        try:
            # Jira issue字段映射
            issue_dict = {
                'project': {'key': settings.JIRA_PROJECT_KEY},
                'summary': bug_report.title,
                'description': bug_report.description,
                'issuetype': {'name': 'Bug'},
                'priority': {'name': self._get_jira_priority(bug_report.severity)},
                'labels': ['ui-regression', 'automated-testing'],
                'customfield_10000': bug_report.url  # 假设这是URL字段
            }
            
            # 创建issue
            issue = self.jira_client.create_issue(fields=issue_dict)
            
            # 添加附件
            for screenshot_type, path in bug_report.screenshots.items():
                if path and Path(path).exists():
                    with open(path, 'rb') as f:
                        self.jira_client.add_attachment(issue=issue.key, attachment=f)
            
            return issue
            
        except Exception as e:
            logger.error(f"Failed to create Jira issue: {str(e)}")
            return None
    
    def _get_jira_priority(self, severity: SeverityLevel) -> str:
        """映射严重程度到Jira优先级"""
        mapping = {
            SeverityLevel.CRITICAL: "Highest",
            SeverityLevel.HIGH: "High",
            SeverityLevel.MEDIUM: "Medium",
            SeverityLevel.LOW: "Low",
            SeverityLevel.INFO: "Lowest"
        }
        return mapping.get(severity, "Medium")