"""Build the public V3.3 report using the last completed Beijing 20:00 boundary."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
from seven_factor_model import CHINA, cutoff

ROOT = Path(__file__).resolve().parents[1]

def latest_completed_origin(now):
    today = now.astimezone(CHINA).date()
    return today if now >= cutoff(today) else today-timedelta(days=1)

def main():
    now = datetime.now(CHINA)
    origin = latest_completed_origin(now)
    output = ROOT/'data/v33-live-report.json'
    subprocess.run([sys.executable, str(ROOT/'scripts/seven_factor_model.py'),
                    '--as-of', origin.isoformat(), '--mode', 'strict', '--output', str(output)],
                   check=True)
    report = json.loads(output.read_text())
    report.update(generated_at=now.isoformat(), deployment_feature='unified-inventory-v1',
                  publication_status='published_research_model',
                  refresh_policy='rebuild on source data or model changes',
                  forecast_note='挂牌价为主要预测目标，缺少可用挂牌时采用成交价并标记补缺。比较端点须同一来源序列；缺少训练样本时留空。')
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    print('Published report prepared for', origin)

if __name__ == '__main__':
    main()
