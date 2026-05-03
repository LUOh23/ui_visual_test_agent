import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
import subprocess
import re
from pathlib import Path

from config.settings import settings
from core.models import VisualDiff, AnalysisResult
from utils.logger import setup_logger

logger = setup_logger(__name__)

class GitAnalyzerAgent:
    """Git分析Agent"""
    
    def __init__(self, repo_path: Optional[str] = None):
        self.repo_path = Path(repo_path) if repo_path else settings.BASE_DIR
        self.git_command = "git"
        
    def find_suspect_commit(
        self, 
        visual_diff: VisualDiff,
        analysis_result: AnalysisResult,
        lookback_days: int = 7
    ) -> Optional[Dict[str, Any]]:
        """查找可疑的提交"""
        
        if not self.repo_path.exists():
            logger.warning(f"Repo path does not exist: {self.repo_path}")
            return None
        
        try:
            # 获取近期提交
            commits = self._get_recent_commits(lookback_days)
            
            if not commits:
                return None
            
            # 分析受影响的文件
            affected_files = self._identify_affected_files(analysis_result)
            
            # 查找匹配的提交
            suspect_commit = self._find_matching_commit(commits, affected_files, analysis_result)
            
            if suspect_commit:
                logger.info(f"Found suspect commit: {suspect_commit['hash'][:8]} "
                          f"by {suspect_commit['author']}")
            
            return suspect_commit
            
        except Exception as e:
            logger.error(f"Failed to find suspect commit: {str(e)}")
            return None
    
    def _get_recent_commits(self, days: int) -> List[Dict[str, Any]]:
        """获取最近的提交"""
        since_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        
        cmd = [
            self.git_command,
            "-C", str(self.repo_path),
            "log",
            f"--since={since_date}",
            "--pretty=format:%H|%an|%ae|%ad|%s",
            "--date=short"
        ]
        
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            commits = []
            
            for line in result.stdout.strip().split('\n'):
                if line:
                    parts = line.split('|', 4)
                    if len(parts) == 5:
                        commit = {
                            'hash': parts[0],
                            'author': parts[1],
                            'email': parts[2],
                            'date': parts[3],
                            'message': parts[4]
                        }
                        commits.append(commit)
            
            return commits
            
        except subprocess.CalledProcessError as e:
            logger.error(f"Git command failed: {e.stderr}")
            return []
    
    def _identify_affected_files(self, analysis_result: AnalysisResult) -> List[str]:
        """识别可能受影响的文件"""
        affected_files = []
        
        # 根据差异类型猜测可能影响的文件
        if analysis_result.diff_type in ["layout_shift", "style_change"]:
            # 可能影响CSS文件
            affected_files.extend(["*.css", "*.scss", "*.less", "*.js", "*.jsx", "*.tsx"])
        
        elif analysis_result.diff_type in ["color_change"]:
            # 可能影响主题或样式文件
            affected_files.extend(["*.css", "*.scss", "theme.*", "colors.*"])
        
        elif analysis_result.diff_type in ["text_change", "element_missing", "element_added"]:
            # 可能影响组件或模板文件
            affected_files.extend(["*.jsx", "*.tsx", "*.vue", "*.html", "*.js"])
        
        return affected_files
    
    def _find_matching_commit(
        self, 
        commits: List[Dict[str, Any]], 
        file_patterns: List[str],
        analysis_result: AnalysisResult
    ) -> Optional[Dict[str, Any]]:
        """查找匹配的提交"""
        
        for commit in commits:
            # 获取提交的变更文件
            changed_files = self._get_commit_changed_files(commit['hash'])
            
            # 检查是否有匹配的文件
            if self._files_match_patterns(changed_files, file_patterns):
                # 检查提交信息是否相关
                if self._commit_message_matches(commit['message'], analysis_result):
                    commit['changed_files'] = changed_files
                    return commit
        
        return None
    
    def _get_commit_changed_files(self, commit_hash: str) -> List[str]:
        """获取提交变更的文件"""
        cmd = [
            self.git_command,
            "-C", str(self.repo_path),
            "show",
            "--name-only",
            "--pretty=format:",
            commit_hash
        ]
        
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return [f.strip() for f in result.stdout.strip().split('\n') if f.strip()]
            
        except subprocess.CalledProcessError:
            return []
    
    def _files_match_patterns(self, files: List[str], patterns: List[str]) -> bool:
        """检查文件是否匹配模式"""
        for file in files:
            for pattern in patterns:
                if pattern.startswith('*'):
                    if file.endswith(pattern[1:]):
                        return True
                elif file == pattern:
                    return True
        return False
    
    def _commit_message_matches(self, message: str, analysis_result: AnalysisResult) -> bool:
        """检查提交信息是否匹配"""
        message_lower = message.lower()
        keywords = []
        
        # 根据分析结果添加关键词
        if "layout" in analysis_result.diff_type:
            keywords.extend(["layout", "css", "style", "ui", "design"])
        if "color" in analysis_result.diff_type:
            keywords.extend(["color", "theme", "palette", "styling"])
        if "component" in str(analysis_result.affected_components).lower():
            keywords.extend(["component", "widget", "element"])
        
        # 检查是否包含关键词
        for keyword in keywords:
            if keyword in message_lower:
                return True
        
        return False
    
    def get_commit_details(self, commit_hash: str) -> Optional[Dict[str, Any]]:
        """获取提交详情"""
        cmd = [
            self.git_command,
            "-C", str(self.repo_path),
            "show",
            "--stat",
            commit_hash
        ]
        
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            
            details = {
                'hash': commit_hash,
                'diff': result.stdout
            }
            
            return details
            
        except subprocess.CalledProcessError as e:
            logger.error(f"Failed to get commit details: {e.stderr}")
            return None