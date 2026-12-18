"""Self-check for the backup guards. Run: pipenv run python test_pgbak.py"""
import os
import shutil
import tempfile

import main
import web

# --- the UI must show user/host/port/db (+schema) and never the password ---
assert web.conn_summary('postgresql://backuper:s3cret@10.0.0.5:5432/shop') == 'backuper@10.0.0.5:5432/shop'
assert web.conn_summary('postgresql://backuper:s3cret@db.example.com/shop') == 'backuper@db.example.com/shop'
assert web.conn_summary('postgres://u:p@h:6543/db?schema=analytics') == 'u@h:6543/db [analytics]'
assert web.conn_summary('postgres://u:p@h/db?options=-csearch_path%3Dofficeboxes') == 'u@h/db [officeboxes]'
assert web.conn_summary('') == '-'
for uri in ['postgresql://backuper:s3cret@10.0.0.5:5432/shop', 'postgres://u:p@h/db?schema=x', 'not a uri']:
    assert 's3cret' not in web.conn_summary(uri) and 'p@' not in web.conn_summary(uri), uri


# --- size guard: a shrinking archive is a failed dump, a growing one is fine ---
assert main.size_dropped(1000, 899) is True
assert main.size_dropped(1000, 900) is False   # exactly -10% is still allowed
assert main.size_dropped(1000, 5000) is False
assert main.size_dropped(None, 1) is False     # first ever backup has no baseline
assert main.size_dropped(0, 1) is False

# --- error summary must survive a multi-thousand-character failing query ---
noisy = '\n'.join([
    'pg_dump: last built-in OID is 16383',
    'pg_dump: reading extensions',
    'pg_dump: error: query failed: ERROR:  canceling statement due to lock timeout',
    'pg_dump: detail: Query was: LOCK TABLE ' + ', '.join(f'public.t{i}' for i in range(300)) + ' IN ACCESS SHARE MODE',
])
summary = main.pg_dump_error_summary(noisy)
assert 'lock timeout' in summary, summary          # the reason survives...
assert len(summary) < 600, len(summary)            # ...and the giant query does not
assert 'reading extensions' not in summary
assert main.pg_dump_error_summary('no errors here') == 'no errors here'  # falls back to the tail

dropped = '\n'.join([
    'pg_dump: dumping contents of table "public.a"',
    'pg_dump: error: Dumping the contents of table "x" failed: PQgetResult() failed.',
    'pg_dump: detail: Error message from server: server closed the connection unexpectedly',
    '\tThis probably means the server terminated abnormally',
    '\tbefore or while processing the request.',
    'pg_dump: detail: Command was: COPY public.x (' + ', '.join(f'c{i}' for i in range(500)) + ') TO stdout;',
    'pg_dump: finished',
])
summary = main.pg_dump_error_summary(dropped)
assert 'server closed the connection' in summary and 'terminated abnormally' in summary, summary
assert 'Command was: COPY' in summary and 'dumping contents' not in summary and 'finished' not in summary
assert len(summary) < 1500, len(summary)

conflict = '\n'.join([
    'pg_dump: error: Dumping the contents of table "x" failed: PQgetResult() failed.',
    'pg_dump: detail: Error message from server: ERROR:  canceling statement due to conflict with recovery',
    'DETAIL:  User query might have needed to see row versions that must be removed.',
    'pg_dump: detail: Command was: COPY public.x TO stdout;',
])
summary = main.pg_dump_error_summary(conflict)
assert 'conflict with recovery' in summary and 'row versions that must be removed' in summary, summary

tb = 'Traceback (most recent call last):\n  File "main.py", line 1, in run\n    boom()\nException: pg_dump exited with 1:\npg_dump: error: x\npg_dump: detail: why'
assert web.split_result(tb) == ('pg_dump exited with 1:\npg_dump: error: x\npg_dump: detail: why', 'Traceback (most recent call last):\n  File "main.py", line 1, in run\n    boom()')
assert web.split_result('Traceback (most recent call last):\n  File "a"\nTimeoutError: slow')[0] == 'TimeoutError: slow'
assert web.split_result('  plain failure ') == ('plain failure', '')
chained = 'Traceback (most recent call last):\n  File "a"\nKeyError: 1\n\nDuring handling of the above exception, another exception occurred:\n\nTraceback (most recent call last):\n  File "b"\nException: final'
assert web.split_result(chained)[0] == 'final'

# --- connection string parsing ---
c = main.parse_postgres_connection_string('postgresql://user:pass@db.example.com:5433/mydb')
assert c['host'] == 'db.example.com' and c['port'] == 5433 and c['database'] == 'mydb', c
c = main.parse_postgres_connection_string('')
assert c['host'] is None and c['database'] == '', c

# --- a dump that cannot run must raise, not produce a tiny "successful" archive ---
if shutil.which('pg_dump') and shutil.which('7z'):
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)
        try:
            main.create_backup('postgresql://nobody@127.0.0.1:1/nodb', 'x.sql.7z', None)
            raise AssertionError('create_backup reported success for an unreachable database')
        except AssertionError:
            raise
        except Exception as e:
            assert 'pg_dump exited with' in str(e), e
        finally:
            os.chdir(cwd)
else:
    print('skipped create_backup check (pg_dump/7z not installed)')

# --- credentials survive the editors they get typed into ---
assert main.clean_credential('  K005abc' + chr(10)) == 'K005abc'
assert main.clean_credential('"K005abc"') == 'K005abc'
assert main.clean_credential("'K005abc'") == 'K005abc'
assert main.clean_credential('K005abc') == 'K005abc'
assert main.clean_credential('   ') is None
assert main.clean_credential(None) is None

# --- telemetry text must never carry a URI password ---
assert main.scrub_secrets('could not connect to postgresql://u:s3cret@h:5432/db') == 'could not connect to postgresql://u:***@h:5432/db'
assert main.scrub_secrets('postgres://u@h/db failed') == 'postgres://u@h/db failed'
assert main.scrub_secrets('postgresql://u:p@ss@h/db x') == 'postgresql://u:***@h/db x'
assert main.scrub_secrets('plain failure text') == 'plain failure text'
assert main.scrub_secrets('x' * 5000) == 'x' * 2000

print('ok')
