"""Generate reproducible media fixtures; no AI benchmark is claimed by these clips."""
import argparse
import subprocess
from pathlib import Path

CASES = {'short': 30, 'conversation': 120, 'long': 300}


def generate(output: Path, names: list[str]) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for name in names:
        seconds = CASES[name]
        target = output / f'{name}-{seconds}s.mp4'
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
            '-f', 'lavfi', '-i', 'color=c=black:s=320x180:r=25',
            '-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate=16000:duration={seconds}',
            '-t', str(seconds), '-c:v', 'libx264', '-preset', 'ultrafast',
            '-c:a', 'aac', '-movflags', '+faststart', str(target)], check=True)
        print(target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=Path('benchmarks/media'))
    parser.add_argument('--cases', nargs='+', choices=CASES, default=['short', 'conversation'])
    args = parser.parse_args()
    generate(args.output, args.cases)
