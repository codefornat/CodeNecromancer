# Hook verification (tasks 8.5 and 8.9)

## Format accepted and source

- Source: current official docs, <https://kiro.dev/docs/hooks/> and <https://kiro.dev/docs/hooks/types/> (fetched 2026-12-04), plus the hook creation tool available in this session, which wrote the files. The installed extensions under `C:\Users\Gallagher\.kiro\extensions` contain no Kiro hook schema (only unrelated `hook` matches in Python/Jupyter extensions).
- Format: v1 standalone JSON, `.kiro/hooks/<id>.json`: `{"version": "v1", "hooks": [{name, description?, trigger, matcher?, action: {type: "agent"|"command", prompt|command}}]}`. Trigger names are PascalCase (`PostFileSave`, `PostFileCreate`, `PostFileDelete`, `PromptSubmit`, `Stop`, and others). For file events `matcher` is a regex tested against the file path.
- The legacy `*.kiro.hook` format (`when`/`then`) was not used or tested. The current docs say `.kiro/hooks/*.json` replaced it in IDE 1.0, so files are named `*.json`, not `*.kiro.hook`.
- Uncertainty: the docs describe the matcher as a regex against the path, not a glob, so `**` globs do not apply. Recursion is expressed as `(.*[\\/])?`. Whether the path given to the matcher is absolute or relative was not documented. The patterns are unanchored at the start, so both work. Command actions are documented for all triggers, but agent actions were used because the task asks the agent to report results.

## Hooks

| File | Trigger | Matcher (regex, JSON-unescaped) | Action |
|---|---|---|---|
| `.kiro/hooks/focused-tests-on-repair-change.json` | PostFileSave | `backend[\\/]app[\\/](workspace\|export\|ai_repairs\|demo_workshop)\.py$` or `backend[\\/]app[\\/]repairs[\\/](.*[\\/])?[^\\/]+\.py$` or `backend[\\/]tests[\\/]test_repairs_[^\\/]+\.py$` | agent: run the fast subset (`test_repairs_engine`, `_deterministic`, `_validator`, `_whitespace`, `test_workshop_workspace`, `test_workshop_apply_smoke`, `-q`) and report. The slow Hypothesis files (`test_workshop_properties_apply/rollback/recovery/fencing`) are excluded and run before checkpoints. |
| `.kiro/hooks/security-review-on-sensitive-change.json` | PostFileSave | `backend[\\/]app[\\/](workspace\|archive\|ai_repairs\|sessions\|ownership\|export)\.py$` or `backend[\\/]app[\\/]repairs[\\/](.*[\\/])?[^\\/]+\.py$` | agent: review the change against `.kiro/steering/security.md` and list findings or "no issues". |
| `.kiro/hooks/api-docs-check-on-router-change.json` | PostFileSave | `backend[\\/]app[\\/]routers[\\/](.*[\\/])?[^\\/]+\.py$` or `backend[\\/]app[\\/]main\.py$` | agent: check the README and `docs/DEPLOYMENT.md` endpoint tables and the design API table, update them or report "no doc change needed". |

The creation tool reported "The hook will be active on the next session start." The hooks nonetheless fired in the same session, in which they were created (see below).

## Attempts

Method: `fs_append` of one line `#` (the tool's file write), then a byte-level removal of those two bytes, then SHA-256 check. A HOOK_INSTRUCTION block appearing in the result of that same tool call counts as "fired". The IDE-level editor save (typing in the editor and pressing Ctrl+S) was not performed, since the agent cannot do that.

| # | Time (local, 2026-12-04) | File | Hook(s) expected | Observed | Evidence |
|---|---|---|---|---|---|
| 1 | about 19:52 | `backend/app/export.py` | focused-tests | fired | HOOK_INSTRUCTION block for focused-tests appeared after the append, with `hook_event_name: PostFileSave` and this file's path. The security hook also fired, as the file is in its list. |
| 2 | about 19:55 | `backend/app/repairs/deterministic.py` (nested) | focused-tests and security | fired (both) | Two HOOK_INSTRUCTION blocks, one for each hook, with this nested path. |
| 3 | about 19:57 | `backend/app/workspace.py` | security | fired | The security block appeared. The focused-tests block also appeared, as expected from its pattern. |
| 4 | about 19:58 | `backend/app/routers/workshop_verify.py` | api-docs | fired | One API docs block appeared, and none of the other hooks fired. |

No pattern correction or retry was needed, as every first attempt fired.

### Nested-file result (separate)

`backend/app/repairs/deterministic.py` fired both the focused-tests hook and the security hook. The recursive pattern `repairs[\\/](.*[\\/])?[^\\/]+\.py$` works for a file directly under `repairs/`. A file two levels deep (for example `repairs/sub/x.py`) was not tested, since no such file exists.

### Actions performed

- After attempt 1 the fast subset was run once: **181 passed, 1 failed** in 106 s. The failure is `test_workshop_workspace.py::test_project_delete_removes_workspace_directory_in_both_modes[public]`. It returns 403 `uploads_disabled` ("Uploading repositories is disabled on this public deployment"). Other agents were editing `config.py`, `routers/*` and tests at the time, so this is most likely caused by those concurrent edits rather than by this task. The run happened after the `export.py` edit had been reverted. No test was changed.
- The tests were not re-run for attempts 2 and 3. The edit was a reverted comment line.
- The security review prompts were not applied as full reviews. The edits were a comment line that was reverted, so there was nothing to review.
- API docs check for attempt 4: no doc change needed, since the change was only a comment that was reverted.

### Restoration

SHA-256 before and after were identical for every file:

- `backend/app/export.py` `3A767A2D...A2924EA0`
- `backend/app/repairs/deterministic.py` `9612AAA2...37C20F`
- `backend/app/workspace.py` `8711CE31...2EA72691B`
- `backend/app/routers/workshop_verify.py` `05E7BDBA...B0E1551`

`git status --short` and `git diff --stat` for those paths show no changes.

## Limitations

- "Fired" means the HOOK_INSTRUCTION block appeared on the result of an agent-tool file write. This shows that the PostFileSave event is delivered for agent writes. It does not prove that a manual save in the editor fires the hooks, although the docs say the same trigger covers that case.
- Whether the matcher receives an absolute or relative path was not independently checked. The observed `file_path` in the hook payload was absolute, and the patterns matched it.
- The tests-passing claim in the hook is only the fast subset. The Hypothesis suites were not run as part of this task.

## Manual verification in Kiro

Open the Kiro explorer view and expand the Agent Hooks section. Confirm the three hooks are listed and enabled. Open `backend/app/export.py` in the editor, add a blank comment line and press Ctrl+S, then check the chat for the hook's prompt (the focused-tests and security prompts). Undo the edit and save again. Repeat with `backend/app/repairs/deterministic.py` and `backend/app/routers/workshop_verify.py`.
