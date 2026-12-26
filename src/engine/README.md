# Compatibility entry points

This directory is not an implementation module. MCP execution and launch code is owned by `../runtime`; the native Engine is owned by [Bridge Engine](../bridge/Engine/).

The existing start/cleanup buttons and installation commands forward to their owners. `.venv` contains the daily Python environment used by RhinoBeyond launchers, beyond and the solver. Each checkout creates its own environment; do not copy or share it. Existing ignored `data` is retained, never migrated or deleted automatically. Document launchers still share slot markers under `../mcp/runtime/data`.

Do not add business logic here. A future removal of these compatibility paths requires an explicit installation migration.

`rebuild_environment.ps1` forwards to MCP maintenance. Its default repairs the daily environment and an existing root `.venv`. `-VerifyOnly` checks both environments without installing packages. `-Development` forwards only to the separate development environment. The implementation and usage are owned by `../runtime/rebuild_environment.ps1` and the root README.
