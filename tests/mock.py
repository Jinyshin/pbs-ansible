"""Build a private copy of the tasks and simulate external commands locally."""
from pathlib import Path
import os
import shlex
import shutil
import sys

root = Path.cwd()
ip = '10.0.0.33'
node = 'worker03'


def prepare(target):
    import yaml
    source = Path(__file__).resolve().parents[1] / 'roles/pbs_mom/tasks'
    mock = [sys.executable, str(Path(__file__).resolve())]

    def isolate(tasks):
        for task in tasks:
            for section in ('block', 'rescue', 'always'):
                isolate(task.get(section, []))
            if 'ansible.builtin.systemd_service' in task:
                task['ansible.builtin.command'] = 'systemd ' + task.pop('ansible.builtin.systemd_service')['state']
            if 'ansible.builtin.command' in task:
                cmd = task['ansible.builtin.command']
                if isinstance(cmd, str):
                    task['ansible.builtin.command'] = {'cmd': shlex.join(mock) + ' ' + cmd}
                else:
                    cmd['argv'] = mock + cmd['argv']
                task['ansible.builtin.command']['chdir'] = str(target)

    for name in ('hosts', 'backup', 'register', 'verify_address', 'verify_vnode'):
        text = (source / (name + '.yml')).read_text().replace('/etc/hosts', str(target / 'hosts'))
        tasks = yaml.safe_load(text)
        isolate(tasks)
        (target / (name + '.yml')).write_text(yaml.safe_dump(tasks, allow_unicode=True, sort_keys=False))
    # Registration starts after the existing PBS configuration has been checked.
    (target / 'config.yml').write_text('[]\n')
    (target / 'hosts').write_text('127.0.0.1 localhost\n')


def run(cmd, args):
    case = os.environ['BL26_CASE']
    target = root / case
    target.mkdir(exist_ok=True)
    calls = target / 'calls'
    with calls.open('a') as log:
        print(cmd, *args, file=log)
    if cmd == 'ip':
        print(f'2: eth0 inet {ip}/24')
    elif cmd == 'getent':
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
    elif cmd not in ('systemd', 'pgrep', 'qmgr'):
        raise ValueError(cmd)
    return 0


if __name__ == '__main__':
    if sys.argv[1] == 'prepare':
        prepare(Path(sys.argv[2]))
    else:
        sys.exit(run(Path(sys.argv[1]).name, sys.argv[2:]))
