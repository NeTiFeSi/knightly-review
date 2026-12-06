#!/usr/bin/env bash
# PostToolUse (Edit|Write): ruff check --fix, then ruff format, on the Python file just edited.
# Lint errors ruff can't fix go back to Claude (exit 2) so it fixes them.
f=$(jq -r '.tool_input.file_path // .tool_response.filePath // empty')
[[ "$f" == *.py && -f "$f" ]] || exit 0
if command -v ruff >/dev/null; then ruff=(ruff); else ruff=(uvx -q ruff); fi
"${ruff[@]}" check --fix --quiet "$f" >/dev/null 2>&1
"${ruff[@]}" format --quiet "$f"
if ! out=$("${ruff[@]}" check --quiet "$f" 2>&1); then
  echo "ruff check found problems in $f:" >&2
  echo "$out" >&2
  exit 2
fi
