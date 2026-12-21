# pbs-ansible

기존 PBS Professional 클러스터에 Rocky Linux 9 x86_64 실행 노드(MoM)를 한 대씩 추가합니다.
기본 실행은 읽기 전용입니다. 설치, 서비스 기동, 배치 허용은 각각 따로 실행합니다.

| 단계 | 대상 | 결과 |
|---|---|---|
| `preflight` | 실행 노드·Primary | OS, 기존 설치, UID·GID 충돌, 서버 버전, vnode, RPM 해시 확인 |
| `hosts` | 모든 PBS 서버 | 실행 노드의 사설 IPv4 확인, 누락된 경우에만 `/etc/hosts`에 추가 |
| `prepare` | 모든 PBS 서버·실행 노드 | 서버 측 주소 재확인 후 실행 노드의 OS·계정 설정, RPM 설치, MoM 설정 및 자동 시작 해제 |
| `register` | 실행 노드·Primary | MoM 기동과 자동 시작 설정, 새 vnode를 offline으로 생성한 뒤 상태 보고와 버전 확인 |
| `release` | Primary | 지정한 vnode의 offline 해제, free와 PBS 버전 확인 |

## 준비

- 제어 머신에 Python 3.12 이상과 SSH 클라이언트를 준비합니다. 아래 명령은 저장소 루트에서 실행합니다.
- 실행 노드는 새 Rocky 9 VM이어야 합니다. Python 3, systemd, iproute, procps-ng, 파일 복사를 위한 SSH/SFTP, 비대화식 sudo가 필요합니다.
- 서버와 실행 노드 사이에 이름 해석 및 사설망 통신을 준비합니다. 사이트의 PBS 포트와 방화벽 규칙을 확인합니다.
- SSH 호스트 키 지문을 별도로 대조합니다. 개인키는 저장소 밖에서 SSH agent 또는 ~/.ssh/config로 지정합니다.
- Primary의 SSH 계정이 읽을 수 있는 EL9 실행 RPM을 준비합니다. 신뢰할 수 있는 배포본의 SHA-256을 별도로 확인합니다.
- Primary가 Active인 상태에서 실행합니다. PBS 서버 관리 작업은 Primary의 sudo 권한을 사용합니다.
- 예시는 PBS 2026.1.0 HA 구성입니다. 단일 서버는 pbs_secondary와 해당 서버 항목을 함께 삭제합니다.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n inventories/example.yml inventories/site.yml
```

인벤토리의 호스트 키는 실제 짧은 호스트명입니다.
`ansible_host`는 SSH 접속 주소, `private_ip`는 PBS 통신 주소입니다.
Primary의 실행 계정과 UID·기본 GID를 확인하고 설치본 경로와 해시를 채웁니다.
`pbs_timezone`에 실행 노드의 시간대를 지정하세요. 예시 인벤토리는 `UTC`를 사용합니다.
이 값은 실행 노드의 OS와 PBS 환경, 백업 폴더의 시각에 적용됩니다.
실제 인벤토리와 RPM은 커밋하지 않습니다.

### 환경별 설정

아래 항목은 필요할 때 `inventories/site.yml`의 `all.vars`에서 재정의합니다.

| 변수 | 기본값 | 적용 범위 |
|---|---|---|
| `pbs_exec` | `/opt/pbs` | 실행 노드의 PBS 바이너리 경로 |
| `pbs_primary_exec` | `pbs_exec`와 같은 값 | Primary에서 qstat, qmgr, pbsnodes를 실행하는 경로의 상위 디렉터리 |
| `pbs_home` | `/var/spool/pbs` | 실행 노드의 로컬 데이터와 pbs_environment |
| `pbs_backup_root` | `/var/backups/pbs-ansible` | 각 호스트의 설정 백업 경로 |
| `pbs_group` | `pbs_user`와 같은 이름 | 실행 계정의 기본 그룹 |

예를 들어 실행 계정이 `pbsworks`이고 기본 그룹이 `hpcusers`이면 `pbs_group: hpcusers`를 지정합니다.
`pbs_gid`는 해당 그룹의 숫자 ID입니다.

실행 노드에만 별도 경로를 쓰려면 기존 Primary 경로도 명시하세요.
예를 들어 `pbs_exec: /srv/pbs`와 `pbs_primary_exec: /opt/pbs`를 함께 지정합니다.
경로는 공백과 상위 디렉터리 참조가 없는 절대 경로를 사용합니다.
신규 설치 때 실행 경로가 기본값과 다르면 RPM 검사와 설치에 같은 `--prefix`를 적용합니다.
설치 후에는 RPM이 기록한 PBS_EXEC와 설정값이 다르면 중단합니다. 기존 설치를 옮기지 않습니다.

릴리스 번호는 입력할 필요가 없습니다.
SHA-256이 일치하는 Primary의 RPM 헤더에서 패키지명, 버전, 릴리스, 아키텍처를 읽습니다.
PBS Execution 패키지인지, 설정한 PBS 버전 및 실행 노드의 배포판과 아키텍처에 맞는지 확인합니다.
기존 설치본과 전송한 파일은 릴리스까지 대조합니다. 지원 범위는 Rocky Linux 9 x86_64입니다.

## 실행

한 번에 한 대만 지정하세요. 단계별로 결과를 확인합니다.
아래 예시의 실행 노드는 `worker03`입니다.

### 1. 사전 점검

```bash
ansible-playbook -i inventories/site.yml playbooks/mom.yml --limit worker03 --check
```

기존 PBS Server·Client 또는 다른 빌드의 실행 패키지가 설치돼 있으면 중단합니다.
신규 설치 시 PBS 설정 파일이나 설치 디렉터리가 남아 있거나 실행 노드와 이름이 정확히 같은 vnode가 등록돼 있어도 중단합니다.
실행 노드에 지정한 시간대가 없거나 기존 사용자·그룹의 이름과 ID가 인벤토리와 충돌하면 중단합니다.
호스트명·IP 충돌과 설치 패키지의 의존성은 해당 변경 단계에서 다시 검사합니다.

### 2. PBS 서버에서 실행 노드 이름 확인 및 등록

DNS가 설정돼 있어도 이 단계를 실행하세요.
`--limit worker03`은 추가할 실행 노드를 지정합니다.
플레이북은 Primary와 구성된 Secondary에서 각각 `getent ahostsv4 worker03`을 실행합니다.

- 인벤토리의 `private_ip`만 나오면 파일을 변경하지 않습니다.
- 이름을 찾지 못하면 해당 서버의 `/etc/hosts`를 백업하고 사설 IPv4를 추가한 뒤 다시 조회합니다.
- 다른 IPv4가 나오거나 기존 항목과 충돌하면 덮어쓰지 않고 중단합니다.

아래 명령의 `pbs_allow_server_hosts=true`는 필요한 경우 서버의 `/etc/hosts` 수정을 허용합니다.

```bash
ansible-playbook -i inventories/site.yml playbooks/mom.yml --limit worker03 -e pbs_stage=hosts -e pbs_allow_server_hosts=true
```

### 3. 설치

실행 노드의 설정을 바꾸기 전에 모든 PBS 서버에서 이름을 다시 조회합니다.
한 곳이라도 실행 노드의 사설 IPv4를 찾지 못하거나 다른 IPv4가 함께 나오면 설치를 중단합니다.
DNS와 `/etc/hosts`를 확인한 뒤 2단계부터 다시 진행하세요.

`register`와 `release`에서도 같은 검사를 수행합니다.
세 단계 모두 서버의 `/etc/hosts`를 수정하지 않습니다.

```bash
ansible-playbook -i inventories/site.yml playbooks/mom.yml --limit worker03 -e pbs_stage=prepare
```

- 실행 노드에서 자기 이름을 조회할 때 인벤토리의 사설 IPv4가 먼저 나오는지 확인합니다.
  이름을 찾지 못하거나 링크 로컬 IPv6가 먼저 나오면 기존 매핑을 확인하고 /etc/hosts를 백업한 뒤 사설 IPv4를 추가합니다.
  다른 IPv4, 기존 파일 항목과의 충돌, 변경 후에도 잘못된 조회 순서가 있으면 중단합니다.
  올바른 IPv4가 우선하면 IPv6 주소가 뒤에 있어도 설정을 유지합니다.
- 실행 노드의 PBS_HOME은 로컬 경로이며 기본값은 `/var/spool/pbs`입니다. 서버 HA 공유 디스크는 연결하지 않습니다.
- 설치본을 Primary에서 제어 머신의 임시 폴더를 거쳐 실행 노드로 전송합니다. SHA-256, 패키지명, 빌드, 아키텍처와 rpm -i --test 결과를 검사합니다.
- RPM이 만든 pbs.conf와 pbs_environment에서 관리하는 값만 맞춥니다. 실행 중인 PBS의 설정은 바꾸지 않습니다.
- 기본 그룹과 실행 계정이 없으면 생성합니다. 기존 사용자와 그룹은 이름과 ID가 일치하면 그대로 사용합니다.
  공유 HOME, 사용자 SSH 인증, 결과 파일 전송은 별도 구성입니다.

### 4. 기동과 등록

승인 후 실행합니다. 신규 vnode는 offline 상태로 등록합니다.

```bash
ansible-playbook -i inventories/site.yml playbooks/mom.yml --limit worker03 -e pbs_stage=register -e pbs_activate=true
```

- 기동 전에 자기 이름의 주소 순서를 다시 확인합니다. 이 단계에서 hosts를 수정하지 않습니다.
- Primary가 새 vnode를 정확히 `offline`으로 보고하고 버전이 일치할 때까지 조회합니다.
  초기 `state-unknown,offline`이나 `pbs_version = unavailable`은 통과하지 못합니다.
  기본값은 최초 조회 후 5초 간격으로 최대 12회 재시도합니다(`pbs_vnode_delay`, `pbs_vnode_retries`).
- MoM 이름, 관리 표식과 할당 Job 유무도 검사합니다. 기존 관리 대상이 이미 `free`라면 조회만 합니다.
- 실패 시 자동 재시작, vnode 삭제, offline 해제는 하지 않습니다. MoM은 실행 중일 수 있습니다.
  실행 노드에서 `getent ahosts worker03`과 MoM 로그를, Primary에서 `/opt/pbs/bin/pbsnodes -v worker03`을 확인하세요.

### 5. 배치 허용

**실행 즉시 대기 중인 일반 PBS Job이 배정될 수 있습니다.**
노드 상태와 작업 큐를 먼저 검토하고 별도 승인 후 한 번만 실행합니다.
기존에 등록한 다른 노드의 offline은 해제하지 않습니다.

```bash
ansible-playbook -i inventories/site.yml playbooks/mom.yml --limit worker03 -e pbs_stage=release -e pbs_release=true
```

해제 직전에 offline 상태, 버전, MoM, 관리 표식과 Job 유무를 다시 검사합니다.
free 확인이 지연되면 상태와 버전, 배정된 Job 및 MoM 로그를 먼저 조회합니다.
시간 초과가 발생해도 offline이 이미 해제됐을 수 있습니다.
테스트 Job은 자동 제출하지 않습니다.

## 백업과 복구

- 각 호스트가 출력한 백업 경로를 확인합니다. 기본 경로는 `/var/backups/pbs-ansible/mom-대상-날짜-시각-접미사/`입니다.
  다른 위치를 쓰려면 `pbs_backup_root`에 절대 경로를 지정하세요.
- 설치 전후 설정 파일은 원래 경로 구조로, vnode 목록은 nodes.before.qmgr로 보관합니다. 전체 qmgr 출력을 일괄 재실행하지 마세요.
- 복구 시 신규 배치를 먼저 차단하고 작업·예약이 없는지 확인합니다. 승인 후 이번에 추가한 vnode와 서비스만 정리합니다.
- 기존 설정은 원본과 비교한 뒤 이번 변경만 복원합니다. OS 시간대·호스트명과 자동 시작 여부도 확인합니다. 사용자 HOME과 PBS 데이터는 자동 삭제하지 않습니다.

## 범위와 근거

`playbooks/mom.yml`이 `roles/pbs_mom/`을 호출합니다.
추후 Access와 Remote Desktop은 별도 플레이북과 역할로 추가할 수 있습니다.
서버 설치, 라이선스, 큐, SELinux·방화벽 정책, AOE, cgroups 설정은 변경하지 않습니다.

PBS Professional 2026.1.0 Big Book 기준입니다.

- Installation & Upgrade Guide §2.1.2.5 IG-8, §2.1.3.4 IG-9, §3.5.2.2 표 3-3 IG-26, §3.5.2.4.i IG-28, §3.5.2.4.vi IG-29
- Administrator’s Guide §3.3.3 AG-45~46, §11.2.5.3.iv AG-409~410, §12.5.1 AG-464~465

- Reference Guide §3.2 RG-248. 서버와 Secondary는 MoM이 자동으로 허용하므로 mom_priv/config에 $clienthost를 추가하지 않습니다.

## 로컬 테스트

```bash
ansible-playbook -i inventories/example.yml tests/syntax.yml --syntax-check
ansible-playbook -i inventories/example.yml tests/inputs.yml
ansible-playbook -i inventories/example.yml tests/validation.yml
ansible-playbook -i inventories/example.yml tests/rpm.yml
```

입력 테스트는 잘못된 경로·시간대·그룹명과 승인 누락을 거부하는지 확인합니다.
사용자명과 기본 그룹명이 다를 때 그룹 생성과 재사용, 기존 GID 충돌 시 중단을 확인합니다.
신규 설치 테스트에서는 이름이 같은 vnode가 있으면 설치를 차단하고, 이름이 비슷한 다른 vnode만 있으면 설치를 진행합니다.

등록 및 RPM 테스트는 예시 인벤토리와 로컬 임시 폴더만 사용합니다.
외부 명령과 서비스 기동을 모의 처리하고 실제 역할의 조건, 재시도 및 hosts 파일 변경을 검사합니다.
서버 한 대에서만 주소가 누락되거나 다른 IPv4가 나와도 실행 노드 준비 전에 중단하는지 확인합니다.
의도한 거부 시나리오도 실패 메시지가 출력됩니다. 마지막의 `failed=0`과 각 시나리오 검증 결과를 확인합니다.

RPM 테스트에서 `7.el9`는 릴리스 번호 변경을 가정한 모의 값입니다. 실제 RPM을 설치하지 않습니다.
