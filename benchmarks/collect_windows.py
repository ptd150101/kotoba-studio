"""Collect real job metrics on the Windows machine after processing a Japanese clip."""
import argparse
import json
import subprocess
from urllib.request import urlopen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('project_id', help='Project ID from the local Kotoba URL/API')
    parser.add_argument('--api', default='http://127.0.0.1:8000')
    args = parser.parse_args()
    base = f'{args.api.rstrip("/")}/api/projects/{args.project_id}'
    with urlopen(base + '/jobs', timeout=10) as response:
        jobs = json.load(response)
    try:
        gpu = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total,driver_version',
                              '--format=csv,noheader'], capture_output=True, text=True, timeout=10)
        print('GPU:', gpu.stdout.strip() if gpu.returncode == 0 else 'unavailable')
    except (OSError, subprocess.TimeoutExpired):
        print('GPU: unavailable')
    completed = [job for job in jobs if job['state'] == 'done'][:2]
    if not completed:
        parser.error('No completed jobs; process the same Japanese clip twice first.')
    for job in reversed(completed):
        with urlopen(base + f'/jobs/{job["id"]}/metrics', timeout=10) as response:
            metrics = json.load(response)
        print(json.dumps({'job_id': job['id'], 'duration_sec': metrics['audio_duration_sec'],
                          'total_sec': metrics['total_measured_ms'] / 1000, 'rtf': metrics['rtf'],
                          'stages_sec': {s['stage']: round(s['duration_ms'] / 1000, 2)
                                         for s in metrics['stages']}}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
