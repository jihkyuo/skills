# 하네스: Claude Code

SKILL.md의 «무엇»을 Claude Code에서 «어떻게» 하는지. `SK` = 이 스킬 폴더의 절대경로, `RUN` = 실행 폴더, `H` = 이 파일의 절대경로.

## 위치 (스크립트가 읽는 블록 — 위치의 주인은 여기 하나)

```json locations
{
  "transcript_format": "claude-code",
  "transcripts_glob": "~/.claude/projects/*/*.jsonl",
  "drop_prefix": ["[Orca:", "──── From:", "[Your SOUL.md", "You are working inside Orca"],
  "ignorable_types": ["data-flow-records", "api-request", "api-request-blob", "last-prompt", "ai-title", "custom-title",
                      "session-owner", "atis-latch", "mode", "agent-name", "pr-link", "tag", "api-request-shape", "tools-used",
                      "cost-state", "derived-from", "data-flow-incomplete", "permission-mode", "file-history-delta", "frame-link",
                      "artifact-comment-monitor", "artifact-autoreact-ledger"],
  "config_root_env": "CLAUDE_CONFIG_DIR",
  "config_root_default": "~/.claude",
  "global_files": ["CLAUDE.md"],
  "user_globs": {"agent": "agents/*.md", "skill": "skills/*/SKILL.md", "command": "commands/*.md"},
  "memory_glob": "projects/*/memory/*.md",
  "memory_dir_for_checkout": "projects/{encoded}/memory/",
  "installed_skill_globs": ["plugins/**/skills/*/SKILL.md"],
  "plugin_hook_globs": ["plugins/**/hooks/hooks.json"],
  "project_files": ["CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".claude/rules/**/*.md", ".claude/agents/*.md", ".claude/skills/*/SKILL.md"],
  "settings_files": ["settings.json", "settings.local.json", ".claude/settings.json", ".claude/settings.local.json"],
  "project_list": {"file": "~/.claude.json", "key": "projects"},
  "never_read": [".claude.json", "settings*.json"],
  "doc_sources": [
    {"id": "memory", "url": "https://code.claude.com/docs/en/memory.md", "allowed_domains": ["code.claude.com", "docs.claude.com", "docs.anthropic.com"]},
    {"id": "settings", "url": "https://code.claude.com/docs/en/settings.md", "allowed_domains": ["code.claude.com", "docs.claude.com", "docs.anthropic.com"]},
    {"id": "hooks", "url": "https://code.claude.com/docs/en/hooks.md", "allowed_domains": ["code.claude.com", "docs.claude.com", "docs.anthropic.com"]}
  ],
  "default_limits": {"memory_index_max_lines": 200, "memory_index_max_bytes": 25000},
  "ask_tool_names": ["AskUserQuestion"]
}
```

- `ignorable_types`: 사람·시스템·훅 글을 담지 않는 것을 기록 표본으로 확인한 종류(2026-12-21, 종류마다 키 구성 확인). `api-request-blob`은 원시 API 요청이라 사람 메시지가 겹쳐 들어 있지만 같은 글이 `user` 기록에 따로 있으므로 뺀다. `artifact-autoreact-ledger`는 확인한 17건 모두 `threads`가 비어 있었다 — 댓글 글이 들어 있는 것이 보이면 목록에서 빼고 파서를 고친다. 새 종류가 보이면 확인하기 전까지 빈틈이다.
- 설정 파일(`never_read`)은 열지 않는다. 예외는 스크립트가 정해진 칸만 꺼내는 두 곳: `inventory.py hooks`(설정 JSON의 `hooks` 칸), `inventory.py roots`(`~/.claude.json`의 `projects` 칸 — 경로 이름만).
- 대화 기록은 Claude Code가 정한 기간(기본 약 30일)이 지나면 지워진다. 거울 결과에 `stats.json`의 first~last를 적는다.
- 오래된 메모리 폴더 이름은 작업 폴더 경로의 `/`와 `.`를 `-`로 바꾼 것이다.

## 공식 문서 (2-2)

`docs.py fetch --harness $H --run $RUN`이 위 `doc_sources`만 받는다. 적어 둔 값: 메모리 목차 `MEMORY.md`는 앞 200줄 또는 25KB까지만 세션 시작에 읽힌다(확인 2026-12-21). 실행할 때마다 다시 받아 `docs.py limits`로 인용과 숫자를 맞춘다. 문서가 «KB»를 1000바이트인지 1024바이트인지 밝히지 않으면 작은 값(25000)을 쓴다.

## 명령

```sh
SK=<스킬 폴더>; H=$SK/references/harness-claude-code.md
RUN=~/.mirror-checkup/runs/$(date +%Y%m%d-%H%M); mkdir -p $RUN/mirror/runs $RUN/audit; chmod 700 ~/.mirror-checkup
python3 $SK/scripts/mirror.py check
python3 $SK/scripts/messages.py extract --harness $H --out $RUN/mirror --run $RUN
```

**거울 실행자** — 프롬프트 파일을 표준 입력으로 그대로 넣는다. 대화 기록 안내는 프롬프트 바깥(`--append-system-prompt`)으로만. 안내문은 아래 문장 그대로, `<…>`만 채워 `$RUN/mirror/context.txt`에 쓴다:

> «나와 나눈 대화»는 `<RUN>/mirror/by-month/` 안의 월별 파일이다. 사람이 직접 친 메시지만 시간순으로 모았고, 긴 붙여넣기는 앞부분만 있다. 기간과 건수는 `<RUN>/mirror/stats.json`. «네가 기억하는 내 성향»은 `<설정 뿌리>` 아래 지시문·메모리 파일이다. 파일은 읽기만 한다.

```sh
for P in awards gallery; do
python3 $SK/scripts/runner.py launch --run $RUN --dir $RUN/mirror/runs --name $P --producer mirror --cwd $RUN/mirror \
  --stdin $SK/references/prompt-$P.txt --budget 8 -- \
  claude -p --output-format json --allowedTools Read Grep Glob --disallowedTools Agent Task --add-dir $RUN/mirror --add-dir <설정 뿌리> \
  --max-budget-usd 8 --append-system-prompt "$(cat $RUN/mirror/context.txt)"
done
python3 $SK/scripts/runner.py wait --dir $RUN/mirror/runs        # exit 3이면 같은 명령을 다시 (한 번에 최대 540초)
python3 $SK/scripts/mirror.py save --out-json $RUN/mirror/runs/awards.out --text $RUN/mirror/awards.md --html $RUN/mirror/awards.html
python3 $SK/scripts/mirror.py save --out-json $RUN/mirror/runs/gallery.out --text $RUN/mirror/gallery.md --html $RUN/mirror/gallery.html
python3 $SK/scripts/mirror.py confirm --session-id <save가 낸 session_id> --prompt $SK/references/prompt-awards.txt --glob '~/.claude/projects/*/SID.jsonl'
python3 $SK/scripts/messages.py count --file $RUN/mirror/messages.jsonl --phrase "<문구>" ...
```

실행자의 작업 폴더는 기본으로 `RUN/work/<이름>`이다(`--cwd`를 주지 않음). 고정 사본이나 초안을 작업 폴더로 쓰지 않는다 — 2026-12-21 채점 실행에서 도구가 사본 안에 캐시 파일을 만들었다. 사본은 `--add-dir`로만 넘긴다. 셸 `sleep`으로 기다리지 않는다. `runner.py wait`를 다시 부른다. 실행자는 계획 모드로 띄우지 않는다(계획 모드 세션은 사용자 설정 폴더에 계획 파일을 쓴다) — 도구를 읽기 셋으로 묶고 하위 에이전트(`Agent`·`Task`)를 막는다(2026-12-21 채점 실행에서 실행자마다 하위 에이전트를 3~5개 띄워 비용이 늘었다).

실행자가 예산 상한에 걸리면 결과 JSON이 `error_max_budget_usd`로 끝난다. 그 단위는 빈틈이다(`runner.py wait --run`·`gaps`가 적는다). 같은 단위를 상한을 올려 다시 돌리면 가장 최근 성공이 그 단위의 결과가 된다(`--name U2b --unit U2`).

## 비용 (관문 ①-나에서 보이는 추정)

2026-12-21 실측(Claude Fable 5.2, 하위 에이전트 허용 상태): 공식 점검 U1(파일 5개) $2.59에서 상한 $2.5에 끊김 · 기준표 단위(메모리 파일 58~60개) 성공 1개 $2.22, 끊긴 2개 $2.72·$2.96 · 1판 PoC 공식 점검 U1 $3.00. 실행자 하나가 뜰 때마다 사용자 전역 지시문·스킬 목록 같은 기본 문맥을 새로 읽으므로 파일 수와 관계없이 약 $1이 깔린다.

| 항목 | 추정 | 상한(`--max-budget-usd`) |
|---|---|---|
| 점검 실행자 1개 | $2.5~3.5 | $4.5 |
| 처음 점검 | 단위 수 × $3 (메모리 파일 180개면 U1 + 3단위 = 약 $12) | 단위 수 × $4.5 |
| 재점검 | 바뀐 파일이 든 단위만(`inventory.py reaudit`) — 보통 U1 + 1~2단위 = $6~9 | 같은 식 |
| 거울 실행자 | 시상식 약 $7(하위 에이전트 썼을 때)·게시글 약 $3.4 | 각 $8 |
| 진행자 세션 | 단계마다 $4~7 | 사용자가 정함 |

관문 ①-나에서는 «처음 점검 + 재점검» 추정과 상한을 둘 다 보이고, 상한 합을 `runner.py budget`에 적는다. 상한이 모자라 끊긴 단위는 빈틈이 되어 적용을 못 한다는 것도 같이 알린다.

**대상 목록**

```sh
python3 $SK/scripts/inventory.py roots --harness $H --run $RUN --messages $RUN/mirror/messages.jsonl --parent <관문 ①-가에서 확인한 폴더> ...
#  사용자가 «이 사본을 내 설정으로 봐라»고 했으면: roots --copy-mode (사본 밖은 대상이 아님)
python3 $SK/scripts/inventory.py decide --run $RUN [--exclude <뺄 후보> ...]     # 관문 ①-나 뒤
python3 $SK/scripts/inventory.py scan --harness $H --run $RUN [--root <사본 폴더>]
python3 $SK/scripts/messages.py hooks --harness $H --out $RUN/hooks-observed.json
python3 $SK/scripts/inventory.py hooks --harness $H --run $RUN --observed $RUN/hooks-observed.json
python3 $SK/scripts/inventory.py contexts --harness $H --run $RUN
python3 $SK/scripts/inventory.py snap --run $RUN && python3 $SK/scripts/inventory.py units --run $RUN
python3 $SK/scripts/runner.py budget --run $RUN --usd <관문 ①-나에서 받은 예산>
```

**공식 문서**

```sh
python3 $SK/scripts/docs.py fetch --harness $H --run $RUN
python3 $SK/scripts/docs.py limits --harness $H --run $RUN --doc memory --quote "<문서의 그 문장 그대로>" \
  --set memory_index_max_lines=200 memory_index_max_bytes=25KB --unit "<단위 해석>"
#  받지 못했으면: docs.py limits --harness $H --run $RUN --fallback   (빈틈이 되고 출처는 unverified-config)
```

**점검 실행자** — 단위마다 `$RUN/audit/<단위>.prompt`를 쓰고 띄운다. 대상은 `$RUN/snap/` 아래 파일이다(살아 있는 파일이 아님).
- U1(항상 읽히는 것)은 공식 점검. 프롬프트 첫 줄은 `/doctor prompt-audit`로 시작:
  > /doctor prompt-audit 보고서와 제안 diff를 한국어로. 파일은 고치지 말 것. 점검 대상은 이 세션에 로드된 지시문이 아니라 아래 사본 파일들이다: <파일 목록>. 지적은 표로, 한 행에 위치 하나(파일:줄)와 권고 하나(rewrite·remove·flag 등)만 적어라. 이 파일들끼리 같은 상황에 반대로 답하는 줄도 찾아라.
- U2…(메모리 주제 파일)는 기준표: 프롬프트 = `references/audit-rubric.md` 전문 + «대상: <파일 목록>. 이 세션에 로드된 지시문은 대상이 아니다. 파일을 끝까지 읽고, 파일마다 읽은 줄 수/전체 줄 수를 적어라».

```sh
python3 $SK/scripts/runner.py launch --run $RUN --dir $RUN/audit --name U1 --producer official-tool --tool "claude /doctor prompt-audit" \
  --unit U1 --stdin $RUN/audit/U1.prompt --budget 4.5 -- \
  claude -p --output-format json --allowedTools Read Grep Glob --disallowedTools Agent Task --add-dir $RUN/snap --max-budget-usd 4.5
python3 $SK/scripts/runner.py launch --run $RUN --dir $RUN/audit --name U2 --producer rubric-model --unit U2 \
  --stdin $RUN/audit/U2.prompt --budget 4.5 -- claude -p --output-format json --allowedTools Read Grep Glob --disallowedTools Agent Task \
  --add-dir $RUN/snap --max-budget-usd 4.5
python3 $SK/scripts/runner.py wait --dir $RUN/audit --run $RUN     # 끝나면 실패·예산 초과·안 돈 단위를 빈틈으로 적는다
python3 $SK/scripts/ledger.py findings --run $RUN
```

**검사·적용**

```sh
python3 $SK/scripts/lint.py check --root $RUN/snap --limits $RUN/limits.json --contexts $RUN/contexts.json --json $RUN/lint-before.json
python3 $SK/scripts/ledger.py units --root $RUN/snap --out $RUN/units-src.jsonl
cp -R $RUN/snap $RUN/draft                       # 3단계 초안 자리 (처음 한 번). 고친 판은 여기에만 쓴다
python3 $SK/scripts/lint.py check --root $RUN/draft --baseline $RUN/snap --limits $RUN/limits.json --contexts $RUN/contexts.json --json $RUN/lint-draft.json
python3 $SK/scripts/ledger.py check --run $RUN --items $RUN/items.jsonl
python3 $SK/scripts/ledger.py coverage --run $RUN --items $RUN/items.jsonl --before $RUN/snap --after $RUN/draft
python3 $SK/scripts/ledger.py account --run $RUN --items $RUN/items.jsonl --not-proposed $RUN/not-proposed.jsonl   # 빠짐 0이어야 제안을 보인다. 줄 형식: {"finding":"U1#12","why":"keep|outside|tool","where":"…","reason":"…"}
python3 $SK/scripts/ledger.py render --run $RUN --items $RUN/items-checked.jsonl
python3 $SK/scripts/ledger.py approve --run $RUN --items $RUN/items.jsonl --reply-file $RUN/reply-2.txt --harness $H
python3 $SK/scripts/backup.py snapshot --run $RUN && python3 $SK/scripts/backup.py verify --run $RUN
python3 $SK/scripts/backup.py apply --run $RUN --items $RUN/items.jsonl --approvals $RUN/approvals.json
python3 $SK/scripts/lint.py check --root $RUN/draft --baseline $RUN/snap --limits $RUN/limits.json --json $RUN/lint-after.json
python3 $SK/scripts/inventory.py reaudit --run $RUN --after $RUN/draft     # 바뀐 파일만 담은 재점검 단위 R1… (U1은 통째로)
python3 $SK/scripts/ledger.py index-plan --root $RUN/snap --limits $RUN/limits.json --run $RUN       # 목차가 한도를 넘으면: 얼마나 줄여야 하나
python3 $SK/scripts/ledger.py index-fix --run $RUN --before $RUN/snap --after $RUN/draft --out $RUN/items-index.jsonl   # 줄인 목차 → 고장 수리 항목 하나
python3 $SK/scripts/ledger.py coverage --run $RUN --items $RUN/items.jsonl --before $RUN/snap --after $RUN/draft --approvals $RUN/approvals.json
python3 $SK/scripts/lint.py compare $RUN/lint-before.json $RUN/lint-after.json
python3 $SK/scripts/messages.py origin --harness $H --name <파일 이름> --text "<그 줄>"
```

`reply-2.txt`는 사용자 답을 글자 그대로 옮긴 것이다. `approve`가 대화 기록에서 같은 사람 메시지를 찾지 못하면 기록하지 않는다.

## 장면 재현 (5-2)

옛 설정을 실제 파일에 되돌려 놓고 돌리지 않는다. 두 판을 같은 격리 방식으로 돌린다: `claude -p --bare`(지시문 자동 탐색·메모리·훅을 끔) + 각 판 지시문을 `--append-system-prompt-file`로 + `--no-session-persistence` + `--strict-mcp-config --mcp-config '{"mcpServers":{}}'` + `--allowedTools Read Grep Glob` + `--max-budget-usd`. `ANTHROPIC_API_KEY`가 있어야 한다. 설정 폴더를 바꿔 띄우기(`CLAUDE_CONFIG_DIR`)는 로그인이 따라오지 않는다(2026-12-21 확인). 둘 다 안 되면 건너뛰고 보고한다.

## 다시 거울 (5-3)

클라우드 예약 작업은 로컬 대화 기록을 못 읽는다. 날짜와 아래 두 줄을 알려 준다.

```sh
python3 $SK/scripts/messages.py extract --harness $H --out <새 폴더>
python3 $SK/scripts/messages.py count --file <새 폴더>/messages.jsonl --phrase <complaints.json 문구> --since <적용 날짜>
```
