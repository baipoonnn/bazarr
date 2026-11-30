# coding=utf-8
# LAPSE sync engine (https://github.com/Schwponaco-org/lapse), run as a subprocess.
# No Bazarr imports, so it can be tested on its own: python3 lapse.py

import json
import os
import re
import shutil
import subprocess

MODES = ('auto', 'nosplit', 'ols', 'split')
_PROGRESS = re.compile(r'(\d{1,3})%\s*$')


def find_binary(configured=''):
    """The configured path when it is an executable, else `lapse` on PATH, else None."""
    if configured:
        return configured if os.path.isfile(configured) and os.access(configured, os.X_OK) else None
    return shutil.which('lapse')


def build_command(lapse, video, srt_in, srt_out, reference=None, mode='auto', penalty=0, confidence=0,
                  snap=False, force=False):
    """LAPSE argv. reference: None/video path (auto), 'a:N', 's:N' or a subtitle file path.
    penalty/confidence 0 mean LAPSE's own default."""
    if mode not in MODES:
        raise ValueError(f'unknown LAPSE mode: {mode}')
    target, track = video, []
    if reference and reference != video:
        if re.fullmatch(r'a:\d+', reference):
            track = ['--audio-track', reference[2:]]
        elif re.fullmatch(r's:\d+', reference):
            track = ['--sub-track', reference[2:]]
        else:
            target = reference  # a subtitle file that is already right
    cmd = [lapse, target, srt_in, mode]
    if mode == 'split' and int(penalty) > 0:
        cmd.append(str(int(penalty)))
    cmd += track + ['--output', srt_out, '--no-backup', '--no-sidecar', '--json']
    if float(confidence) > 0:
        cmd += ['--confidence', str(confidence)]
    if snap:
        cmd.append('--snap')
    if force:
        cmd.append('--force')
    return cmd


def parse_progress(line):
    """'Listening to the audio 40%' -> 40, anything else -> None."""
    m = _PROGRESS.search(line)
    return min(int(m.group(1)), 100) if m else None


def run(cmd, on_progress=None, timeout=3600):
    """Run LAPSE; returns its --json report as a dict. Raises RuntimeError with LAPSE's own reason when it
    wrote nothing (exit 3 = unsure/nothing, 2 = too few lines, 1 = I/O error, 255 = bad option)."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env={**os.environ, 'LAPSE_PROGRESS': '1'})
    tail = []
    try:
        for line in proc.stderr:  # text mode splits on \r too, so in-place progress lines arrive one by one
            pct = parse_progress(line)
            if pct is not None and on_progress:
                on_progress(pct)
            elif line.strip():
                tail = (tail + [line.strip()])[-5:]
        stdout = proc.communicate(timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        proc.kill()
        raise RuntimeError(f'LAPSE timed out after {timeout} s')
    report = {}
    for line in reversed(stdout.splitlines()):
        if line.strip().startswith('{'):
            report = json.loads(line)
            break
    if proc.returncode != 0 or not report.get('written'):
        why = report.get('why') or report.get('verdict') or ' / '.join(tail) or 'no report'
        raise RuntimeError(f'LAPSE exit {proc.returncode}: {why}')
    return report


def describe(report):
    """One line for Bazarr's history, e.g. 'mode auto/recut, 3 parts, offsets -0.20/+1.80/+3.90 s, sigma 12.3'."""
    offsets = report.get('offsets') or [report.get('offset_ms', 0)]
    parts = '/'.join(f'{o / 1000:+.2f}' for o in offsets)
    ratio = report.get('ratio', 1)
    stretch = f', stretch {ratio:.4f}' if ratio not in (0, 1) else ''
    return (f"mode {report.get('mode', '?')}, {report.get('parts', 1)} part(s), offsets {parts} s{stretch}, "
            f"sigma {report.get('sigma', 0):.1f}, verdict {report.get('verdict', '?')}")


if __name__ == '__main__':
    import sys
    import tempfile

    v, i, o = '/m/ep.mkv', '/m/ep.th.srt', '/m/ep.th.synced.srt'
    assert build_command('lapse', v, i, o, reference=v) == \
        ['lapse', v, i, 'auto', '--output', o, '--no-backup', '--no-sidecar', '--json']
    c = build_command('lapse', v, i, o, reference='s:0', mode='split', penalty=6, confidence=10, snap=True,
                      force=True)
    assert c == ['lapse', v, i, 'split', '6', '--sub-track', '0', '--output', o, '--no-backup', '--no-sidecar',
                 '--json', '--confidence', '10', '--snap', '--force'], c
    assert build_command('lapse', v, i, o, reference='a:1', mode='auto', penalty=6)[4:6] == ['--audio-track', '1']
    assert build_command('lapse', v, i, o, reference='/m/ep.en.srt')[1] == '/m/ep.en.srt'
    try:
        build_command('lapse', v, i, o, mode='fast')
        raise AssertionError('bad mode accepted')
    except ValueError:
        pass
    assert parse_progress('Listening to the audio 40%\n') == 40 and parse_progress('Reading the video') is None

    # run() against a fake lapse: progress on stderr, report on stdout, exit code from the verdict
    with tempfile.TemporaryDirectory() as d:
        fake = os.path.join(d, 'lapse')
        with open(fake, 'w') as f:
            f.write('#!/bin/sh\nprintf "Listening 10%%\\rListening 90%%\\n" >&2\n'
                    'if [ "$FAKE_VERDICT" = solid ]; then\n'
                    ' echo \'{"mode":"auto/recut","verdict":"solid","written":true,"parts":2,'
                    '"offsets":[-200,1800],"ratio":1,"sigma":12.3}\'; exit 0; fi\n'
                    'echo \'{"verdict":"unsure","written":false,"why":"the audio does not back this up"}\'; exit 3\n')
        os.chmod(fake, 0o755)
        assert find_binary(fake) == fake and find_binary(os.path.join(d, 'missing')) is None
        seen = []
        os.environ['FAKE_VERDICT'] = 'solid'
        rep = run([fake], on_progress=seen.append)
        assert seen == [10, 90], seen
        assert describe(rep) == 'mode auto/recut, 2 part(s), offsets -0.20/+1.80 s, sigma 12.3, verdict solid'
        os.environ['FAKE_VERDICT'] = 'unsure'
        try:
            run([fake])
            raise AssertionError('unsure result accepted')
        except RuntimeError as e:
            assert 'exit 3' in str(e) and 'does not back this up' in str(e), e
    print('lapse.py self-test OK')
    sys.exit(0)
