# Assisted campaign corrections

When the operator asks to intervene in stalled research or connect a VS Code
correction to a campaign, own the full procedure below. This does not apply
to ordinary maintenance. Never infer a binding from a title or a symbol.

1. Get the exact task UUID from the operator or the founder alert. If missing
   or ambiguous, ask. Set CLI to the absolute path of
   scripts/research_intervention.py in this checkout. Use Python 3.10+.
   Run `python3 "$CLI" inspect TASK_UUID` and confirm the returned question,
   campaign, status, attempt and plan. If the work has already progressed,
   reassess rather than overwriting it. Do not edit an active worker workspace.
2. Diagnose read-only. From the repo being repaired, BEFORE editing, run
   `python3 "$CLI" begin TASK_UUID relative/file.py tests/test_case.py`
   listing all intended files, including new tests. Keep the returned session
   UUID. Never include credentials, raw datasets or unrelated edits. If the
   scope changes, bind a separate session before editing additional files.
3. Reproduce offline. Add a failing regression, make the smallest appropriate
   fix, then run the actual focused test through
   `python3 "$CLI" test SESSION_UUID .venv/bin/python -m pytest -q tests/test_case.py`.
   Supply a command directly, not shell syntax. Check the private test.log
   for the intended assertions and no skips. Rerun after edits. Never invent
   a passing result, user time or missing before snapshot.
4. Run `python3 "$CLI" report --help`. Report with the same session ID,
   precise failure and change, stage, kind, regression identifier and actual
   active operator seconds (ask if unknown). Use --check only for a relevant
   transferable discovery check. Use sanitized summaries, never secrets,
   commands, raw logs or private reasoning. For an uncertain delivery run
   `python3 "$CLI" retry SESSION_UUID` rather than starting again. A conflict
   requires investigation; do not silently rebind to a new attempt.
5. Return task ID, session ID, tests, selected reminder or reason for none,
   and the acknowledged event digest. Explain outstanding verification,
   release, authorization and handback. Reporting does NOT grant permission
   to deploy, requeue, modify frozen science, trade or promote anything.

Details: docs/runbooks/rdi-001-002-discovery-baseline.md.
