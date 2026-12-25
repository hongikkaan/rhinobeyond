# Public query and write responses

The [generated tool reference](../../TOOL-DECLARATIONS-CURRENT.md) specifies each tool’s inputs, result fields and follow-up calls. `tools/list` publishes the declarations for the current connection. Read fields directly from the JSON object in `structuredContent`. Tool errors preserve `isError` and give diagnostics in the object. Images and files remain separate content blocks; capture warnings and estimates are in `structuredContent.warnings` and `structuredContent.usage`. Open fields such as a script’s `result` or an asset `manifest` retain their original values.

## Field selection

Where a tool accepts `field_groups`, an empty array selects the summary. Named groups add available fields and `all` selects all supported groups. Omission uses the tool’s documented default. `include_ids` controls optional IDs where offered. Discovery keys such as Scene IDs in `scene_07-list` tool and view IDs in `inspect_03-get_document_context` tool are always available. Detail queries can omit the ID used to select that record. In group-based queries, audit timestamps are available through `audit` or `all` where supported.

Drawing recipe and diagram catalogue field groups are defined in [drawing/recipes.py](drawing/recipes.py) and [diagram/catalogue.py](diagram/catalogue.py). Both use [query_output.py](query_output.py) to select fields for detail or list results and preserve error and completion evidence.

Check the returned status, completeness and mutation evidence before acting on a result. Required reconciliation can follow a successful write with a lost acknowledgement. An uncertain operation calls for observation or receipt lookup before retry.
