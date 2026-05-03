import asyncio
import logging
import sys
import json
from pathlib import Path
from typing import List, Optional
import argparse

from core.orchestrator import UI_Test_Orchestrator
from config.settings import settings
from utils.logger import setup_logger

logger = setup_logger(__name__)

def load_urls_from_file(filepath: str) -> List[str]:
    """从文件加载URL列表"""
    try:
        filepath = Path(filepath)
        if filepath.suffix == '.json':
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return data.get('urls', [])
        else:  # 假设是文本文件，每行一个URL
            with open(filepath, 'r', encoding='utf-8') as f:
                return [line.strip() for line in f if line.strip() and not line.startswith('#')]
    except Exception as e:
        logger.error(f"Failed to load URLs from {filepath}: {str(e)}")
        return []

async def main():
    """主函数"""
    parser = argparse.ArgumentParser(description='UI Visual Test Agent')
    parser.add_argument('--urls', nargs='+', help='List of URLs to test')
    parser.add_argument('--urls-file', help='File containing URLs (JSON or text)')
    parser.add_argument('--save-baseline', action='store_true', help='Save screenshots as baseline')
    parser.add_argument('--schedule', action='store_true', help='Run on schedule')
    parser.add_argument('--interval', type=int, default=30, help='Schedule interval in minutes')
    parser.add_argument('--single', action='store_true', help='Run single test and exit')
    parser.add_argument('--config', help='Path to config file')
    
    args = parser.parse_args()
    
    # 加载URLs
    urls = []
    
    if args.urls:
        urls = args.urls
    elif args.urls_file:
        urls = load_urls_from_file(args.urls_file)
    else:
        # 默认测试一些示例URL
        urls = [
            "https://example.com",
            "https://github.com",
            "https://reactjs.org"
        ]
        logger.warning(f"No URLs provided, using default URLs: {urls}")
    
    if not urls:
        logger.error("No URLs to test")
        sys.exit(1)
    
    logger.info(f"Starting UI Visual Test Agent with {len(urls)} URLs")
    
    # 创建协调器
    config = {}
    if args.config:
        try:
            with open(args.config, 'r') as f:
                config = json.load(f)
        except Exception as e:
            logger.error(f"Failed to load config: {str(e)}")
    
    orchestrator = UI_Test_Orchestrator(config)
    
    if args.schedule:
        # 运行定时测试
        orchestrator.run_scheduled_test(urls, args.interval)
    elif args.single:
        # 运行单次测试
        bug_reports = await orchestrator.test_urls(urls, args.save_baseline)
        
        if bug_reports:
            logger.info(f"Found {len(bug_reports)} bugs:")
            for report in bug_reports:
                logger.info(f"  - {report.id}: {report.title}")
            
            # 输出摘要报告
            summary = orchestrator.get_bug_summary()
            logger.info(f"Bug summary: {summary}")
        else:
            logger.info("No bugs found.")
    else:
        # 交互式模式
        while True:
            print("\n" + "="*50)
            print("UI Visual Test Agent")
            print("="*50)
            print("1. Run test")
            print("2. View test history")
            print("3. View bug summary")
            print("4. Update baseline")
            print("5. Exit")
            
            choice = input("\nEnter choice (1-5): ").strip()
            
            if choice == "1":
                bug_reports = await orchestrator.test_urls(urls)
                if bug_reports:
                    print(f"\nFound {len(bug_reports)} bugs:")
                    for i, report in enumerate(bug_reports, 1):
                        print(f"{i}. [{report.severity.value.upper()}] {report.title}")
                        print(f"   URL: {report.url}")
                        print(f"   Type: {report.diff_type.value}")
                        print()
            elif choice == "2":
                days = input("Enter number of days (default 7): ").strip()
                days = int(days) if days.isdigit() else 7
                history = orchestrator.get_test_history(days)
                print(f"\nTest history (last {days} days):")
                for record in history[-10:]:  # 显示最近10条
                    print(f"{record['timestamp']}: {record['url']} - "
                          f"{'Bug' if record.get('bug_reported') else 'OK'}")
            elif choice == "3":
                days = input("Enter number of days (default 7): ").strip()
                days = int(days) if days.isdigit() else 7
                summary = orchestrator.get_bug_summary(days)
                print(f"\nBug summary (last {days} days):")
                print(f"Total tests: {summary['total_tests']}")
                print(f"Bugs found: {summary['bugs_found']}")
                print(f"By type: {summary['by_type']}")
                print(f"By severity: {summary['by_severity']}")
            elif choice == "4":
                confirm = input("Update baseline for all URLs? (y/N): ").strip().lower()
                if confirm == 'y':
                    await orchestrator.test_urls(urls, save_baseline=True)
                    print("Baseline updated.")
            elif choice == "5":
                print("Goodbye!")
                break
            else:
                print("Invalid choice.")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("UI Visual Test Agent stopped by user")
    except Exception as e:
        logger.error(f"UI Visual Test Agent crashed: {str(e)}")
        sys.exit(1)