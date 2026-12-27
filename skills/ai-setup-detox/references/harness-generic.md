# 하네스: 그 밖의 로컬 에이전트

Claude Code·Codex가 아닌 로컬 에이전트에서 쓴다.

1. 대화 기록·지시문·메모리 위치를 그 에이전트의 공식 문서에서 찾는다. 못 찾으면 사용자에게 한 번 묻는다.
2. `harness-claude-code.md`의 위치 블록을 본떠 새 블록을 실행 폴더에 쓰고(`RUN/harness-local.md`), 스크립트에 `--harness RUN/harness-local.md`로 넘긴다. 대화 기록 형식이 두 파서(`claude-code`·`codex`)와 다르면 거울은 건너뛰고 «기록 형식을 읽을 수 없음»을 빈틈에 적는다.
3. 공식 점검 도구가 없다고 본다. 점검 실행자를 따로 띄울 수 없으면 진행자가 실행 단위를 하나씩 차례로 기준표로 본다(`--producer rubric-model`과 같은 취급 — [AI 판단]).
4. 공식 문서 목록(`doc_sources`)이 없으므로 한도는 `docs.py limits --fallback`이고 범위는 `partial`이다. 제안까지만 낸다.
