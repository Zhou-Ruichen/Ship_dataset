<!-- TRELLIS:START -->
# Trellis Instructions

These instructions are for AI assistants working in this project.

This project is managed by Trellis. The working knowledge you need lives under `.trellis/`:

- `.trellis/workflow.md` — development phases, when to create tasks, skill routing
- `.trellis/spec/` — package- and layer-scoped coding guidelines (read before writing code in a given layer)
- `.trellis/workspace/` — per-developer journals and session traces
- `.trellis/tasks/` — active and archived tasks (PRDs, research, jsonl context)

If a Trellis command is available on your platform (e.g. `/trellis:finish-work`, `/trellis:continue`), prefer it over manual steps. Not every platform exposes every command.

If you're using Codex or another agent-capable tool, additional project-scoped helpers may live in:
- `.agents/skills/` — reusable Trellis skills
- `.codex/agents/` — optional custom subagents

Managed by Trellis. Edits outside this block are preserved; edits inside may be overwritten by a future `trellis update`.

<!-- TRELLIS:END -->

# Research Work

Follow `.trellis/workflows/research.md` (research workflow) and the shared guidelines in
`.trellis/spec/shared/research-minimal.md`. Work directly: do not invoke the
native Trellis planning, check, or finish-work skills automatically; use the
task CLI only when a durable task record is useful. Use other specs under
`.trellis/spec/` for concrete coding questions. Run software verification
(tests, builds) only when explicitly requested. Preserve the data-product
definitions, source records, units, release boundaries and downstream
interfaces described in the project documents.

## Python execution convention: run from repo root

Run all four processing packages and the tests with `python -m` from the **repo
root** (`/mnt/data2/00-Data/ship/`). The working directory is then on
`sys.path`, relative inputs and outputs resolve against the repository, and no
installation or `PYTHONPATH` edit is needed.

```bash
python -m ncei.download verify --work /tmp/tierB_gapfill
python -m ncei.trackline manifest --run-label sample --sample-n-files 5
python -m ncei.swath run --cruises RR0913 --workers 8 \
  --output-root ncei/derived/swath_rebuild_check/example
python -m jamstec.multibeam manifest --help
python -m unittest discover _common/tests
pytest _common/tests/                                   # if pytest is installed
```

Every package and subcommand supports `--help` without starting processing.
Read the relevant package README for input roots, output roots, full-run gates
and resume contracts. JAMSTEC accepts `--project-root` before the command for an
isolated project layout; swath accepts explicit data, raw and output roots.

The remaining files under `ncei/code/` are legacy download scripts, retained
only until the old zero-estimate-pool download ends. New download work uses
`python -m ncei.download`; do not move or rename the legacy scripts while that
download invokes them. Trackline, swath, JAMSTEC and frozen analysis scripts are
not in `ncei/code/`; use `docs/code_archive.md` for historical paths.

To check that a module merely imports, execute it from `/tmp` with `python -I`
and `importlib`, adding the repository root explicitly inside the checker when
needed, so that no repo-relative outputs are reachable.
