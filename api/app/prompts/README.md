# Prompts

The AI summary's system prompt, one file per version: `summary_vN.md`, where the
file name is `PROMPT_VERSION` in `app/services/summary.py`. The API reads the file
for the current version once at startup and refuses to start if it is missing.

- Never edit a released version in place. Every stored summary records the
  `prompt_version` that wrote it, so that file must stay exactly as it was.
- To change the prompt: add `summary_vN+1.md`, set `PROMPT_VERSION` to match and
  add its sha256 to `RELEASED_PROMPTS` in `tests/test_summary.py` (that test
  fails if a released file changes).
- The file is sent to the model byte for byte: no front matter, and no trailing
  newline unless the prompt should end with one.
