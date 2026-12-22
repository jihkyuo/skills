# 하네스: Codex

명령 모양은 `harness-claude-code.md`와 같고, 다른 점만 적는다. `H` = 이 파일의 절대경로.

## 위치

```json locations
{
  "transcript_format": "codex",
  "transcripts_glob": "~/.codex/sessions/**/*.jsonl",
  "drop_prefix": [],
  "ignorable_types": [],
  "config_root_env": "CODEX_HOME",
  "config_root_default": "~/.codex",
  "global_files": ["AGENTS.md", "AGENTS.override.md"],
  "user_globs": {"prompt": "prompts/*.md", "skill": "skills/*/SKILL.md"},
  "memory_glob": "memories/*.md",
  "memory_dir_for_checkout": "memories/",
  "installed_skill_globs": [],
  "plugin_hook_globs": [],
  "project_files": ["AGENTS.md", "AGENTS.override.md"],
  "settings_files": [],
  "never_read": ["config.toml", "auth.json"],
  "doc_sources": [
    {"id": "agents-md", "url": "https://developers.openai.com/codex/guides/agents-md", "allowed_domains": ["developers.openai.com", "openai.com"]}
  ],
  "default_limits": {"memory_index_max_lines": 200, "memory_index_max_bytes": 32768},
  "ask_tool_names": []
}
```

- 지시문은 전역 `AGENTS.md`(설정 폴더)와 레포 뿌리에서 작업 폴더까지의 `AGENTS.md`·`AGENTS.override.md`가 이어 붙어 읽힌다. 합친 크기 한도(`project_doc_max_bytes`, 기본 32 KiB로 알려짐)는 실행할 때 `docs.py`로 다시 확인한다. 메모리 폴더 위치와 한도도 문서로 확인하고, 문서에 없으면 그 칸은 «못 읽음»이 아니라 «해당 없음»으로 적는다.
- `memory_index_max_*` 이름은 스크립트 공용 이름이다. Codex에서는 «합친 지시문 크기 한도»로 읽는다.
- **공식 점검 도구가 없다.** 모든 점검 실행자는 `--producer rubric-model`이고, 그 지적은 언제나 [AI 판단]이다.
- 대화 기록 파서는 `response_item`의 사용자 메시지만 사람 발언으로 본다. `<environment_context>`·`<user_instructions>`로 시작하는 글은 끼운 글이다.
- 유래 찾기(`messages.py origin`)는 아직 Claude Code 기록만 된다. Codex에서는 «유래 못 찾음»으로 적는다.

## 실행자

```sh
codex exec --sandbox read-only --skip-git-repo-check -C $RUN/snap - < $RUN/audit/U2.prompt
```

`runner.py launch ... --producer rubric-model -- codex exec --sandbox read-only --skip-git-repo-check -C $RUN/snap -`로 띄운다(표준 입력은 `--stdin`으로). 비용은 출력에 남지 않으므로 `.done`의 `cost_usd`는 비고, 예산은 실행 수로만 지킨다. 거울 실행자도 같은 꼴로, 프롬프트 파일을 표준 입력으로 그대로 넣는다.
