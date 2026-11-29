"""Conservative documentation selection and fail-closed required CI gate."""
import json
from pathlib import PurePosixPath
import sys

HEAVY = {'portable', 'compatibility', 'freebsd', 'analysis', 'valgrind'}


def documentation(path):
    p = PurePosixPath(path)
    if any(c in path for c in '\r\n\0') or '..' in p.parts:
        return False
    if path in {'README.md', 'ROADMAP.md', 'AGENTS.md', 'CONTRIBUTING.md',
                'SECURITY.md', 'THIRD_PARTY_NOTICES.md', 'LICENSE', 'man/gin.1'}:
        return True
    return (path.startswith('docs/') and
            (p.suffix == '.md' or (path.startswith('docs/upstream/grappa/') and
             (p.suffix == '.json' or p.name in {'SHA256SUMS', 'LICENSE'}))))


def gate(results):
    if set(results) != HEAVY | {'changes', 'documentation'}:
        raise ValueError('Missing or unexpected CI jobs')
    changes = results['changes']
    runtime = changes.get('outputs', {}).get('runtime')
    if changes['result'] != 'success' or runtime not in {'true', 'false'}:
        raise ValueError('Change classification did not succeed')
    if results['documentation']['result'] != 'success':
        raise ValueError('Documentation/policy checks did not succeed')
    expected = 'success' if runtime == 'true' else 'skipped'
    if any(results[name]['result'] != expected for name in HEAVY):
        raise ValueError('Runtime jobs did not match the selected validation profile')


def main():
    if sys.argv[1:] == ['classify']:
        raw = sys.stdin.buffer.read()
        paths = raw.decode('utf-8', errors='replace').split('\0')[:-1] if raw.endswith(b'\0') else []
        print('false' if paths and all(map(documentation, paths)) else 'true')
    elif sys.argv[1:] == ['gate']:
        gate(json.load(sys.stdin))
        print('All selected CI checks passed.')
    else:
        raise ValueError('Usage: ci_policy.py classify | gate')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError) as exc:
        raise SystemExit(str(exc)) from exc
