"""Build a private copy of the tasks and simulate external commands locally."""
from pathlib import Path
import os
import shlex
import shutil
import sys

root = Path.cwd()
ip = '10.0.0.33'
node = 'worker03'


def prepare(target, rpm=False):
    import yaml
    source = Path(__file__).resolve().parents[1] / 'roles/pbs_mom/tasks'
    mock = [sys.executable, str(Path(__file__).resolve())]

    def isolate(tasks):
        for task in tasks:
            for section in ('block', 'rescue', 'always'):
                isolate(task.get(section, []))
            if 'ansible.builtin.setup' in task:
                task['when'] = False  # Use synthetic facts from the play.
            if task.get('register') == 'timezone_file':
                task['ansible.builtin.stat']['path'] = str(target / 'zones') + '/{{ pbs_timezone }}'
            if task.get('register') == 'identities':
                task['environment'] = {'MOCK_WORKER': '1'}
            if task.get('register') == 'existing_paths':
                task['ansible.builtin.stat']['path'] = str(target / 'empty') + '{{ item }}'
            if 'ansible.builtin.systemd_service' in task:
                task['ansible.builtin.command'] = 'systemd ' + task.pop('ansible.builtin.systemd_service')['state']
            if task.get('register') == 'server_lookup':
                task['environment'] = {'MOCK_SERVER': task['delegate_to']}
            if 'ansible.builtin.command' in task:
                cmd = task['ansible.builtin.command']
                if isinstance(cmd, str):
                    task['ansible.builtin.command'] = {'cmd': shlex.join(mock) + ' ' + cmd}
                elif isinstance(cmd['argv'], str):
                    cmd['argv'] = '{{ ' + repr(mock) + ' + (' + cmd['argv'][2:-2] + ') }}'
                else:
                    cmd['argv'] = mock + cmd['argv']
                task['ansible.builtin.command']['chdir'] = str(target)

    files = ('main', 'verify_server_hosts', 'prepare', 'hosts', 'backup', 'register', 'verify_address', 'verify_vnode')
    if rpm:
        files = ('inspect', 'verify_rpm', 'prepare', 'install', 'config', 'backup')
    for name in files:
        text = (source / (name + '.yml')).read_text().replace('/etc/hosts', str(target / 'hosts'))
        text = text.replace('/etc/pbs.conf', str(target / 'pbs.conf'))
        tasks = yaml.safe_load(text)
        if name == 'prepare' and rpm:
            # Record account creation arguments without running either system module.
            accounts = []
            for task in tasks:
                for module, keys in [('group', ['name', 'gid']), ('user', ['name', 'uid', 'group'])]:
                    args = task.get('ansible.builtin.' + module)
                    if args:
                        accounts.append({'when': task['when'], 'ansible.builtin.command': {
                            'argv': [module] + [args[k] for k in keys]}})
            assert len(accounts) == 2
            tasks = accounts
        elif name == 'prepare':
            # Keep only the worker's hosts task. Never run OS or package changes.
            tasks = [t for t in tasks if t.get('ansible.builtin.include_tasks') == 'hosts.yml']
            assert len(tasks) == 1
            tasks[0]['vars']['peers'] = [node]
        isolate(tasks)
        (target / (name + '.yml')).write_text(yaml.safe_dump(tasks, allow_unicode=True, sort_keys=False))
    if rpm:
        (target / 'zones/Asia').mkdir(parents=True)
        (target / 'zones/Asia/Singapore').touch()
        (target / 'package.rpm').write_text('fixture')
        (target / 'home').mkdir()
        (target / 'home/pbs_environment').write_text('TZ=UTC\n')
        return
    # Input, installation and configuration checks have separate test suites.
    for name in ('inputs', 'inspect', 'config'):
        (target / (name + '.yml')).write_text('[]\n')
    (target / 'hosts').write_text('127.0.0.1 localhost\n')


def run(cmd, args):
    case = os.environ['BL26_CASE']
    target = root / case
    target.mkdir(exist_ok=True)
    calls = target / 'calls'
    with calls.open('a') as log:
        print(cmd, *args, file=log)
        if 'MOCK_SERVER' in os.environ:
            print('lookup', os.environ['MOCK_SERVER'], file=log)
    if cmd == 'rpm':
        return simulate_rpm(case, args)
    if cmd == 'hostname':
        print('pbs-master')
    elif cmd == 'qstat':
        print('server_state = Active\nserver_host = pbs-master\npbs_version =', os.environ['BL26_VERSION'])
    elif cmd == 'qmgr' and case == 'same_vnode':
        print(f'create node {node}')
    elif cmd == 'qmgr' and case == 'other_vnodes':
        print(f'create node batch-{node}')
        print(f'create node {node}0')
    elif cmd == 'ip':
        print(f'2: eth0 inet {ip}/24')
    elif cmd == 'getent':
        server = os.environ.get('MOCK_SERVER')
        if server:
            assert args == ['ahostsv4', node]
            if server == 'pbs-master' and case == 'primary_missing':
                return 2
            if server == 'pbs-second':
                if case in ('secondary_missing', 'register_missing', 'release_missing'):
                    return 2
                if case in ('wrong_ip', 'multiple_ips'):
                    print('10.0.0.99 STREAM worker03')
                    if case == 'wrong_ip':
                        return 0
            print(ip, 'STREAM worker03')
            print(ip, 'DGRAM worker03')
            return 0
        if args[0] in ('passwd', 'group'):
            if case == 'new_group' and os.environ.get('MOCK_WORKER'):
                return 2
            if args[0] == 'passwd':
                print('pbsworks:x:1001:1001')
            else:
                group = 'hpcusers' if case == 'existing_group' else 'pbsworks'
                if args[1] not in (group, '1001'):
                    return 2
                print(f'{group}:x:1001:')
            return 0
        if args[0] == '-s':
            if case == 'alias':
                print('::1 localhost worker03')
                return 0
            return 2
        installed = (root / 'hosts').read_text().count(f'{ip} {node}\n')
        if case == 'missing' and not installed:
            return 2
        if args[0] == 'ahosts' and (case in ('stuck', 'before_start', 'alias') or (case == 'ipv6' and not installed)):
            print('fe80::17ff:fe00:2db2%2 STREAM worker03')
        print('10.0.0.99' if case == 'conflict' else ip, 'STREAM worker03')
    elif cmd == 'cp':
        src = Path(args[-2])
        dst = Path(args[-1]) / src.relative_to('/')
        dst.parent.mkdir(parents=True)
        shutil.copy2(src, dst)
    elif cmd == 'python3':
        assert Path(args[-2]).read_bytes() == Path(args[-1]).read_bytes()
    elif cmd == 'pbsnodes':
        state = 'free' if case == 'free' or 'state-=offline' in calls.read_text() else 'offline'
        if case == 'after_release' and state == 'free':
            state = 'down'
        version = os.environ['BL26_VERSION']
        if case == 'timeout' or (case == 'delayed' and calls.read_text().count('pbsnodes -v') == 1):
            state, version = 'state-unknown,offline', 'unavailable'
        if case == 'wrong_version':
            version = '2024.1.3'
        print(node)
        print('     Mom =', 'other' if case == 'wrong_mom' else node)
        print('     state =', state)
        print('     pbs_version =', version)
        print('     comment = ansible-mom-' + ('other' if case == 'wrong_marker' else node))
        if case == 'busy':
            print('     jobs = 99.server/0')
    elif cmd not in ('systemd', 'pgrep', 'qmgr', 'group', 'user'):
        raise ValueError(cmd)
    return 0


def simulate_rpm(case, args):
    if args[0] == '-i':
        assert os.environ['PBS_SERVER'] == 'pbs-master'
        assert Path(os.environ['PBS_HOME']).samefile(root / 'home')
        expected = [] if case == 'stock' else ['--prefix', '/srv/pbs']
        assert args[1:-1] == (['--test'] if '--test' in args else []) + expected
        assert Path(args[-1]).read_text() == 'fixture'
        return 0
    assert args[0] in ('-qp', '-qa')
    assert args[1:3] == ['--queryformat', r'%{NAME} %{VERSION} %{RELEASE} %{ARCH}\n']
    if args[0] == '-qa' and case not in ('installed', 'old_release', 'wrong_exec'):
        return 0
    name = 'pbspro-server' if case == 'wrong_name' else 'pbspro-execution'
    version = '2024.1.3' if case == 'bad_version' else os.environ['BL26_VERSION']
    arch = 'aarch64' if case == 'bad_arch' else 'x86_64'
    release = {'stock': '0.el9', 'bad_os': '0.el8', 'malformed': '(none)'}.get(case, '7.el9')
    if case == 'old_release' and args[0] == '-qa':
        release = '0.el9'
    if case == 'swapped' and Path(args[-1]).name == 'execution.rpm':
        release = '9.el9'
    print(name, version, release, arch)
    return 0


if __name__ == '__main__':
    if sys.argv[1] in ('prepare', 'prepare_rpm'):
        prepare(Path(sys.argv[2]), sys.argv[1] == 'prepare_rpm')
    else:
        if Path(sys.argv[1]).name in ('qstat', 'qmgr', 'pbsnodes'):
            assert Path(sys.argv[1]).parent == Path(os.environ['MOCK_PRIMARY_EXEC']) / 'bin'
        sys.exit(run(Path(sys.argv[1]).name, sys.argv[2:]))
