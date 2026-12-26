"""Run only global-agent tests against a new owned socket-only PG17 cluster."""
from datetime import UTC, datetime
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BIN = Path('/opt/homebrew/opt/postgresql@17/bin')


def main():
    directory = Path(tempfile.mkdtemp(prefix='os-agent-exam-pg-', dir='/private/tmp'))
    directory.chmod(0o700)
    socket = directory / 'socket'; socket.mkdir(mode=0o700)
    (directory / 'pgpass').touch(mode=0o600, exist_ok=False)
    output = ROOT / 'outputs/20261025-global-course-agent' / directory.name
    output.mkdir(exist_ok=False)
    env = {key: value for key, value in os.environ.items() if not key.startswith(('OS_AGENT_', 'PG'))}
    env.update(PGPASSFILE=str(directory / 'pgpass'), OS_AGENT_EXAM_POSTGRES_SOCKET=str(socket),
               PYTHONPATH=f'{ROOT / "backend/src"}:{ROOT}', PATH=str(BIN) + ':' + env.get('PATH', ''))
    receipt = {'started_at': datetime.now(UTC).isoformat(), 'directory': str(directory),
               'socket_only': True, 'production_connection': False, 'data_retained': True}
    try:
        subprocess.run([str(BIN / 'initdb'), '-D', str(directory / 'data'), '--username=os_agent_fixture_admin',
                        '--auth-local=trust', '--auth-host=reject', '--no-locale', '-E', 'UTF8'],
                       env=env, check=True, capture_output=True, timeout=40)
        subprocess.run([str(BIN / 'pg_ctl'), '-D', str(directory / 'data'), '-l', str(directory / 'server.log'),
                        '-o', f"-c listen_addresses='' -c unix_socket_permissions=0700 -k {socket} -p 55436", '-w', 'start'],
                       env=env, check=True, capture_output=True, timeout=40)
        with (output / 'tests.log').open('x') as log:
            result = subprocess.run([sys.executable, '-m', 'pytest', '-q', '--tb=short',
                f'--junitxml={output / "tests.xml"}', 'backend/tests/test_course_agent_postgres.py'],
                env=env, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=180)
        receipt['pytest_exit_code'] = result.returncode
    finally:
        if (directory / 'data/postmaster.pid').exists():
            stopped = subprocess.run([str(BIN / 'pg_ctl'), '-D', str(directory / 'data'), '-m', 'fast', '-w', 'stop'],
                                     env=env, capture_output=True, timeout=40)
            receipt['owned_cluster_stopped'] = stopped.returncode == 0
        receipt['finished_at'] = datetime.now(UTC).isoformat()
        (output / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'evidence': str(output), **receipt}))
    if receipt.get('pytest_exit_code') != 0 or not receipt.get('owned_cluster_stopped'):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
