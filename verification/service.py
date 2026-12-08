#!/usr/bin/env python3
"""Check repeated autonomous UART service with independent wire observations."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
from run import ROOT, digest, execute


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tool-dir', type=Path)
    parser.add_argument('--timeout', type=int, default=180)
    args = parser.parse_args()
    env = os.environ.copy()
    tool_dir = args.tool_dir or ROOT.parents[1]/'work/tools/oss-cad-suite'
    if tool_dir.is_dir():
        env['PATH'] = os.pathsep.join([str(tool_dir/'bin'), str(tool_dir/'lib'), env.get('PATH', '')])
    iv = shutil.which('iverilog', path=env.get('PATH'))
    vv = shutil.which('vvp', path=env.get('PATH'))
    output = ROOT/'build/service'
    output.mkdir(parents=True, exist_ok=True)
    sources = ['src/pl_engine.v', 'verification/tb_uart_service.sv',
               'verification/service.py', 'verification/run.py', 'programs/uart_echo_service.hex']
    missing = [name for name in sources if not (ROOT/name).is_file()]
    report = {
        'evidence_level': 'independent RTL wire test of continuous UART service',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'sources_sha256': {name: digest(ROOT/name) for name in sources if (ROOT/name).is_file()},
        'runner_sha256': digest(Path(__file__)),
        'scope': 'Engine plus two-stage input synchronizer and resolved digital pins; synchronous behavioral instruction store.',
        'assumptions': ['40 MHz clock, 347-clock UART bits, at least 100 clocks idle after the response stop interval.',
                        'First request at least 32 clocks after START; valid half-duplex frames only.',
                        'TX FIFO permanently empty and RX FIFO permanently full; the service must use neither.'],
        'limitations': ['This is not a whole-top/SRAM, gate-level, physical timing, analog or metastability test.',
                        'The independent peer checks a finite sequence of requests, not all indefinitely long histories.'],
    }
    if missing or not iv or not vv:
        report.update(status='BLOCKED', reason='Missing sources or Icarus tools', missing=missing)
    else:
        report['tools'] = {'iverilog': execute([iv, '-V'], env, 20), 'vvp': execute([vv, '-V'], env, 20)}
        executable = output/'service.vvp'
        report['compile'] = execute([iv, '-g2012', '-Wall', '-s', 'tb_uart_service', '-o', str(executable),
                                     'src/pl_engine.v', 'verification/tb_uart_service.sv'], env, args.timeout)
        if report['compile']['exit_code'] != 0:
            report['status'] = 'COMPILE_ERROR'
        else:
            result = execute([vv, str(executable)], env, args.timeout)
            report['run'] = result
            report['status'] = ('PASS' if result['exit_code'] == 0 and 'PASS tb_uart_service' in result['stdout']
                                else 'TIMEOUT' if result['exit_code'] is None else 'FAIL')
        if any(digest(ROOT/name) != expected for name, expected in report['sources_sha256'].items()):
            report.update(status='STALE', reason='Source changed during execution')
    (output/'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(report['status'])
    if 'run' in report:
        print(report['run']['stdout'], end='')
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
