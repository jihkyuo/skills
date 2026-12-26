# 하네스: Claude Code

SKILL.md의 «무엇»을 Claude Code에서 «어떻게» 하는지. `SK` = 이 스킬 폴더의 절대경로, `RUN` = 실행 폴더, `H` = 이 파일의 절대경로.

## 위치 (스크립트가 읽는 블록 — 위치의 주인은 여기 하나)

```json locations
{
  "transcript_format": "claude-code",
  "transcripts_glob": "~/.claude/projects/*/*.jsonl",
  "drop_prefix": [
    "[Orca:",
    "──── From:",
    "[Your SOUL.md",
    "You are working inside Orca"
  ],
  "ignorable_types": [
    "data-flow-records",
    "api-request",
    "api-request-blob",
    "last-prompt",
    "ai-title",
    "custom-title",
    "session-owner",
    "atis-latch",
    "mode",
    "agent-name",
    "pr-link",
    "tag",
    "api-request-shape",
    "tools-used",
    "cost-state",
    "derived-from",
    "data-flow-incomplete",
    "permission-mode",
    "file-history-delta",
    "frame-link",
    "artifact-comment-monitor",
    "artifact-autoreact-ledger"
  ],
  "config_root_env": "CLAUDE_CONFIG_DIR",
  "config_root_default": "~/.claude",
  "global_files": [
    "CLAUDE.md"
  ],
  "user_globs": {
    "agent": "agents/*.md",
    "skill": "skills/*/SKILL.md",
    "command": "commands/*.md"
  },
  "memory_glob": "projects/*/memory/*.md",
  "memory_dir_for_checkout": "projects/{encoded}/memory/",
  "installed_skill_globs": [
    "plugins/**/skills/*/SKILL.md"
  ],
  "plugin_hook_globs": [
    "plugins/**/hooks/hooks.json"
  ],
  "project_files": [
    "CLAUDE.md",
    "CLAUDE.local.md",
    "AGENTS.md",
    ".claude/rules/**/*.md",
    ".claude/agents/*.md",
    ".claude/skills/*/SKILL.md"
  ],
  "settings_files": [
    "settings.json",
    "settings.local.json",
    ".claude/settings.json",
    ".claude/settings.local.json"
  ],
  "project_list": {
    "file": "~/.claude.json",
    "key": "projects"
  },
  "never_read": [
    ".claude.json",
    "settings*.json"
  ],
  "doc_sources": [
    {
      "id": "memory",
      "url": "https://code.claude.com/docs/en/memory.md",
      "allowed_domains": [
        "code.claude.com",
        "docs.claude.com",
        "docs.anthropic.com"
      ]
    },
    {
      "id": "settings",
      "url": "https://code.claude.com/docs/en/settings.md",
      "allowed_domains": [
        "code.claude.com",
        "docs.claude.com",
        "docs.anthropic.com"
      ]
    },
    {
      "id": "hooks",
      "url": "https://code.claude.com/docs/en/hooks.md",
      "allowed_domains": [
        "code.claude.com",
        "docs.claude.com",
        "docs.anthropic.com"
      ]
    },
    {
      "id": "commands",
      "url": "https://code.claude.com/docs/en/commands.md",
      "allowed_domains": [
        "code.claude.com",
        "docs.claude.com",
        "docs.anthropic.com"
      ]
    }
  ],
  "default_limits": {
    "memory_index_max_lines": 200,
    "memory_index_max_bytes": 25000
  },
  "ask_tool_names": [
    "AskUserQuestion"
  ],
  "run_root": "~/.ai-setup-detox/runs",
  "runner": {
    "cmd": [
      "env",
      "CLAUDE_CODE_PROMPT_CACHE_TTL=5m",
      "claude",
      "-p",
      "--safe-mode",
      "--output-format",
      "json"
    ],
    "budget": [
      "--max-budget-usd",
      "{usd}"
    ],
    "tools": [
      "--tools",
      "{tools}"
    ],
    "read_tools": "Read,Grep,Glob",
    "add_dir": [
      "--add-dir",
      "{dir}"
    ],
    "model": [
      "--model",
      "{model}"
    ],
    "system_file": [
      "--append-system-prompt-file",
      "{file}"
    ],
    "no_persist": [
      "--no-session-persistence"
    ],
    "official_tool": "claude /doctor prompt-audit",
    "transcript_glob": "~/.claude/projects/*/SID.jsonl",
    "transcript_dir": "~/.claude/projects/{encoded}"
  },
  "prices_per_mtok": {
    "model": "claude-opus-5-5",
    "write_5m": 5,
    "write_1h": 8,
    "read": 0.2,
    "output": 20,
    "measured_on": "2026-12-23"
  },
  "estimate": {
    "bytes_per_token": 1.8,
    "runner_base_tokens": 5000,
    "official_base_tokens": 60000,
    "official_turns": 6,
    "official_out": 18000,
    "rubric_out": 30000,
    "rewrite_out_per_line": 70,
    "body_pass_max_bytes": 60000,
    "mirror_out": {
      "awards": 11000,
      "gallery": 16000
    }
  },
  "mirror_guide": "«나와 나눈 대화»는 아래 «대화 후보»다. 사람이 직접 친 메시지 {human}건({first} ~ {last}) 가운데 스크립트가 말투·감정·반복이 드러난 것과 달마다 고른 것 {picked}건을 시간순으로 모았고, 긴 글은 앞부분만 있다. «네가 기억하는 내 성향»은 아래 «설정 요약»이다. 도구는 쓰지 않는다. 여기 없는 발언·날짜는 지어내지 않는다.",
  "home_config_dirs": [
    "~/.claude"
  ]
}
```

- `ignorable_types`: 사람·시스템·훅 글을 담지 않는 것을 기록 표본으로 확인한 종류(2026-12-21, 종류마다 키 구성 확인). `api-request-blob`은 원시 API 요청이라 사람 메시지가 겹쳐 들어 있지만 같은 글이 `user` 기록에 따로 있으므로 뺀다. `artifact-autoreact-ledger`는 확인한 17건 모두 `threads`가 비어 있었다 — 댓글 글이 들어 있는 것이 보이면 목록에서 빼고 파서를 고친다. 새 종류가 보이면 확인하기 전까지 빈틈이다.
- 설정 파일(`never_read`)은 열지 않는다. 예외는 스크립트가 정해진 칸만 꺼내는 두 곳: `inventory.py hooks`(설정 JSON의 `hooks` 칸), `inventory.py roots`(`~/.claude.json`의 `projects` 칸 — 경로 이름만).
- 대화 기록은 Claude Code가 정한 기간(기본 약 30일)이 지나면 지워진다. 거울 결과에 기간을 적는다.
- 오래된 메모리 폴더 이름은 작업 폴더 경로의 `/`와 `.`를 `-`로 바꾼 것이다.

## 실행자 (`runner` 블록) — 왜 이 모양인가

- `--safe-mode`: 사용자 전역 지시문·스킬·플러그인·훅·MCP·자동 메모리를 끄고 로그인은 그대로 쓴다. 빈 세션 하나가 $0.22 → $0.009로 줄었다(2026-12-23 실측, Opus 5.5 — 끄기 전에는 시작할 때마다 기본 맥락 약 2만 8천 토큰을 새로 썼다). 공식 점검 `/doctor prompt-audit`는 안전 모드에서도 돈다(같은 날 확인). `--bare`는 구독 로그인에서 «Not logged in»으로 못 쓴다.
- `CLAUDE_CODE_PROMPT_CACHE_TTL=5m`: 구독 사용자의 `-p` 세션은 기본이 1시간 캐시(`ephemeral_1h`, 쓰기 $8/백만)다. 몇 분짜리 실행자는 5분 캐시(쓰기 $5/백만)면 된다. 결과 JSON의 `usage.cache_creation.ephemeral_5m_input_tokens`로 확인한다(같은 날 실측: 1시간 0 · 5분만 찍힘). 공식 문서: env-vars의 `CLAUDE_CODE_PROMPT_CACHE_TTL`(v2.1.242+), `FORCE_PROMPT_CACHING_5M`.
- 도구: 공식 점검은 `Read,Grep,Glob`만(`--tools`로 목록 자체를 줄여 도구 설명 맥락도 준다). 빈 곳 점검과 거울은 도구 없음(`--tools ""`) — 읽을 것을 스크립트가 프롬프트에 붙인다. 하위 에이전트 도구가 목록에 없으니 실행자가 하위 에이전트를 띄울 수 없다(2026-12-21에는 실행자마다 3~5개를 띄워 비용이 늘었다).
- `--no-session-persistence`: 점검 실행자의 대화 기록을 남기지 않는다(사본 내용이 대화 기록 폴더에 남지 않게). 거울 실행자만 기록을 남긴다 — 첫 메시지가 원문과 같았는지 `mirror.py confirm`이 그 기록으로 확인한다.
- 실행자의 작업 폴더는 `RUN/work/<이름>`(거울은 `RUN/mirror`, 두 거울이 같은 앞부분 캐시를 나누게). 고정 사본·초안을 작업 폴더로 쓰지 않는다 — 사본은 `--add-dir`로만 넘긴다. 셸 `sleep`으로 기다리지 않는다. `steps.py wait`를 다시 부른다. 실행자를 계획 모드로 띄우지 않는다.
- 예산 상한에 걸린 실행자는 결과 JSON이 `error_max_budget_usd`로 끝나고 그 단위는 빈틈이다. 상한을 올려 다시 돌리면 가장 최근 성공이 그 단위의 결과가 된다(`runner.py launch --name U2b --unit U2`).

## 공식 문서

`steps.py prepare`가 `doc_sources`를 받고, 메모리 문서에서 «200줄 또는 25KB» 문장을 찾아 한도로 적는다(`docs.py limits`). 문장이 없거나 숫자가 다르면 하네스 값으로 대신하고 빈틈이 된다. 문서가 «KB»를 1000바이트인지 1024바이트인지 밝히지 않으면 작은 값(25000)을 쓴다.

## 명령

```sh
SK=<스킬 폴더>; H=$SK/references/harness-claude-code.md; S="python3 $SK/scripts/steps.py"
$S start --harness $H [--copy <사본 폴더>] [--parent <상위 폴더> ...]   # 관문 ①-가: RUN=…·레포 후보·거울 질문 한 줄(추정 포함)
$S prepare --run $RUN [--exclude <뺄 후보> ...]                       # 관문 ①-나 재료: 실행 단위·추정·상한
$S audit --run $RUN --budget <USD>                                    # 실행자 띄우고 기다림 → RUN/findings.md
$S wait --run $RUN                                                    # audit·reaudit·mirror가 exit 3이면
$S draft --run $RUN                                                   # 3단계: 뼈대·네 고침·초안 다시 짓기·목차 수리·검사 (통과할 때까지)
$S index --run $RUN                                                   # 목차가 80%를 넘을 때: 작업표 → 실행자 1번(+1) → 뜻 대조해 반영
python3 $SK/scripts/ledger.py approve --run $RUN --items $RUN/items.jsonl --reply-file $RUN/reply-2.txt --harness $H   # RUN/check.ok가 그 항목이어야 함
$S apply --run $RUN                                                   # 백업·적용·기계 검사·재점검(바뀐 것만, 실행자 1개)
$S mirror --run $RUN                                                  # 거울: 관문 ①-가에서 «예»일 때만
$S cost --run $RUN                                                    # 실행자별 캐시 쓰기 5분/1시간·읽기·출력
$S clean --run $RUN [--keep-backup] [--yes]                           # 실행 폴더와 실행자 대화 기록 폴더 지우기 (--yes 없이는 목록만)
```

`audit`·`wait`·`reaudit`·`apply`·`mirror`는 실행자를 최대 9분(`--max 540`) 기다린다 — 셸 명령 제한 시간을 10분(600000ms)으로 주고 부른다. 제한 시간에 끊겨도 실행자는 따로 돌고 있으니 `wait`를 다시 부른다.

3단계에서 쓰는 낱개 명령(필요할 때만 — `draft`가 대부분을 한다. 항목 형식은 `references/items-format.md`):

```sh
python3 $SK/scripts/ledger.py index-plan --root $RUN/draft --limits $RUN/limits.json --run $RUN   # 목차에서 다시 쓸 줄
python3 $SK/scripts/messages.py origin --harness $H --name <파일 이름> --text "<그 줄>"
python3 $SK/scripts/messages.py count --file $RUN/mirror/messages.jsonl --phrase "<문구>" ...
```

## 비용 (관문 ①-나에서 보이는 추정)

`steps.py prepare`가 단위마다 추정과 상한(추정 × 1.3, 최소 $0.5)을 표로 낸다. 값은 위 `prices_per_mtok`·`estimate`에서 온다(Opus 5.5 실측 단가: 5분 캐시 쓰기 $5 · 1시간 $8 · 캐시 읽기 $0.2 · 출력 $20, 백만 토큰당). 실측(2026-12-23, 메모리 약 180개·전역 지시문 1개·에이전트 3개, 거울 포함 전체 1회): 실행자 $3.67(거울 $0.75 · 공식 점검 $0.85 · 빈 곳 점검 $1.03 · 재점검 $1.05) + 진행 세션 $3.39 = **$7.06**. 거울을 빼면 약 $6. 빈 곳 점검은 출력이 추정(1만 토큰)보다 큰 2.75만 토큰이었다.

| 항목 | 무엇이 값을 정하나 |
|---|---|
| 공식 점검 U1 | 공식 점검 지시문(약 6만 토큰) + 항상 읽히는 파일 크기 |
| 빈 곳 점검 U2 | 스크립트가 고른 메모리 크기(본문 전체·앞부분·설명 줄) + 대조용 지시문 |
| 재점검 R1 | 바뀐 파일만(항상 읽히는 파일이 바뀌었으면 그 묶음 통째로) — 실행자 1개 |
| 거울 | 대화 후보(기본 300줄) + 설정 요약. 두 번째 거울은 첫 거울의 캐시를 읽는다 |
| 진행 세션 | 사용자의 세션. 돌 때마다 맥락 전체를 다시 읽으므로 왕복 수가 값을 정한다 — 묶음 명령을 쓰는 이유 |

관문 ①-나에서는 처음 점검과 재점검 추정·상한을 둘 다 보이고, 상한 합을 예산으로 받는다. 상한이 모자라 끊긴 단위는 빈틈이 되어 적용을 못 한다는 것도 같이 알린다.

## 장면 재현 (5-2)

옛 설정을 실제 파일에 되돌려 놓고 돌리지 않는다. 두 판을 같은 격리 방식으로 돌린다: `runner` 블록의 명령(안전 모드 — 사용자 지시문·메모리·훅이 꺼진다) + 각 판 지시문을 `--append-system-prompt-file`로 + `--tools Read,Grep,Glob` + `--max-budget-usd`. 기본은 장면 1개다. 사용자가 원하면 더.

## 다시 거울 (5-3)

클라우드 예약 작업은 로컬 대화 기록을 못 읽는다. 날짜와 아래 두 줄을 알려 준다.

```sh
python3 $SK/scripts/messages.py extract --harness $H --out <새 폴더>
python3 $SK/scripts/messages.py count --file <새 폴더>/messages.jsonl --phrase <complaints.json 문구> --since <적용 날짜>
```
