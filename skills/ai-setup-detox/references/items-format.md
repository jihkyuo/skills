# 항목 형식 (진행자용 — 스크립트 소스를 읽지 않아도 되게)

`steps.py draft`가 처음 돌 때 지적에서 항목 뼈대(`RUN/items.jsonl`, 목록은 `RUN/skeleton.md`)를 만들고, 항목대로 `RUN/draft/`를 다시 짓고, 검사를 돌린다. 너는 **고칠 것만** `RUN/items-edits.jsonl`에 한 줄씩 쓰고 `steps.py draft`를 다시 부른다. `items.jsonl`을 통째로 다시 쓰지 않는다.

## 고침 줄 (`items-edits.jsonl`)

```json
{"id": "S012", "new": "고친 글 전체(그 조각 자리에 들어갈 글)"}
{"id": "S013", "drop": true}
{"id": "S014", "action": "그대로"}
{"id": "S015", "action": "지움"}
{"id": "S016", "deviation": "공식 점검과 다르게 하는 이유 — 사용자에게 보인다"}
{"id": "P01", "action": "고침", "file": "config/CLAUDE.md", "lines": [77, 77], "effect": "실제로 생기는 일", "evidence": [{"type": "ai-judgment", "note": "왜"}], "new": "…"}
```

- 마지막 꼴은 뼈대에 없는 새 항목이다. `id`는 `P`로 시작한다.
- `needs: new`인 항목은 `new`를 주면 풀린다. `needs: dest`는 옮길 곳이 사본 밖이면 `RUN/not-proposed.jsonl`에 `{"finding": "...", "why": "outside", "where": "…"}`로 적고 항목은 `drop`.
- `question`이 붙은 항목은 **권장안을 항목 자체에 담는다**: 승인 = 권장안대로 한다, «보류» = 안 한다. «그대로 + 질문»은 `check`가 보류한다 — 승인으로 권장안을 반영할 길이 없기 때문이다. 목차 합치기도 스크립트가 «합침 + 질문» 항목(`M…`)으로 먼저 만든다.
- `(메인 세션에만)` 표시는 **새 규칙이 아니다** — `더함`도 사용자 발언 근거도 필요 없고, 따로 승인만 받는다. `mark`가 붙은 항목의 `new`에서 표시를 빼면 `check`가 보류한다. 제목을 고칠 때도 표시를 남긴다.
- `move_note`가 붙은 항목(«한 레포 사정이 전역에»)은 전역 파일의 그 줄을 일반화해 고친다. 갈 곳이 사본 밖이어도 «제안 안 함 — outside»로 두지 않는다(`outside`는 고칠 곳 자체가 사본 밖일 때만).

## 칸

| 칸 | 뜻 |
|---|---|
| `action` | 지움 · 고침 · 옮김 · 합침 · 그대로 · 더함 |
| `file` + `lines` | 자리. `lines` 없이 `file`만이면 파일 전체(지움·옮김·합침 — `whole: true`가 붙고, 다시 지어도 파일째 처리된다) |
| `new` | 고친 글 / 옮겨 갈 글. 그 조각 전체를 대신한다 |
| `dest` | 옮김·합침·더함의 목적지(사본 안 상대 경로) |
| `effect` | 2칸 «실제로 생기는 일» |
| `evidence` | `official-audit`(지적 id) · `official-doc`(문서 id + 인용) · `user-said`(메시지 id + 인용) · `ai-judgment`(note) |
| `deviation` | 같은 자리의 공식 점검 권고보다 약하게 할 때 이유(없으면 `check`가 보류한다) |

`units`·`now`·`fate`·`dropped_terms`·`dropped_flips`는 `check`가 채운다(`ledger.py fill`). 부정·«만»·«모든»이 생기거나 빠지면 `dropped_flips`가 붙어 따로 승인이 된다. 범위 표시 `(메인 세션에만)`도 그렇다.

## 메모리 목차

목차(`MEMORY.md`)의 고친 판은 다시 지어도 남는다. 지운 파일의 줄은 스크립트가 뺀다. 한도의 80%를 넘으면 `steps.py index`(작업표 `RUN/index-sheet.json` → 실행자 한 번 → `draft.py index-apply`가 뜻 대조)를 쓴다. 거부된 줄(`RUN/index-refused.json`)은 답 파일로 `draft.py index-apply --answers`에 다시 넘긴다. 초안 목차를 직접 고치면 다시 지을 때 사라진다(다시 짓기는 `index-apply`가 저장한 답만 남긴다). 설명은 뜻 전체를 한 문장으로 — 앞부분만 남기거나 «하지 마라»를 빼면 거부된다.

## 줄 없는 지적

공식 점검 요약 절의 줄 없는 지적(«파일 전체를 줄일 것» 류)은 원자 지적이 아니라 `official-audit` 근거로 쓰면 보류된다. 그 지적을 받아 만든 항목에 `{"type": "ai-judgment", "note": "…", "finding": "U1#3"}`로 인용하면 행방이 잡힌다. 빈 곳 점검의 줄 없는 행은 그 파일의 파일 전체 항목(또는 한 규칙짜리 메모리 파일이면 그 파일의 아무 항목)이 받는다.

## 공식 점검이 «둡니다»라고 한 지적

위치가 없는 공식 지적이 «둡니다»·«적용하지 않았습니다»처럼 그대로 둔다고 했으면 항목을 만들지 말고 `RUN/not-proposed.jsonl`에 `{"finding": "U1#44", "why": "keep"}`로 적는다. 권고 그대로 따르지 않을 항목은 `deviation`에 이유를 쓰면 보류가 풀린다(꼬리표 «권고와 다르게»가 붙는다).
