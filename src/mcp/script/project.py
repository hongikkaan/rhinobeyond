"""Register project-scoped execution and retained result reads on bound workers."""
from pydantic import StrictBool, StrictInt

from rhinobeyond.managed_paths import relative_path
from rhinobeyond.script.output import execution_output
from rhinobeyond.tool_declarations import public_tool


def register(mcp, *, execute, artifact_directory, read_execution):
    @public_tool(mcp, "script_03-get_execution", annotations={'readOnlyHint': True, 'destructiveHint': False})
    def get_rhino_execution(request_id: str = "", include_result: StrictBool = True,
                            include_stdout: StrictBool = False, result_fields: list[str] | None = None,
                            offset: StrictInt = 0, limit: StrictInt = 100, include_ids: StrictBool = True,
                            include_diagnostics: StrictBool = False) -> dict:
        if read_execution is None:
            raise RuntimeError("Managed RhinoCode execution is unavailable in this server.")
        if type(include_diagnostics) is not bool:
            raise ValueError("include_diagnostics must be a boolean.")
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("offset must be nonnegative and limit must be 1-1000 rows.")
        if result_fields is not None and (not isinstance(result_fields, list)
                or any(not isinstance(field, str) or not field for field in result_fields)):
            raise ValueError("result_fields must contain nonempty top-level result keys.")
        result = read_execution(request_id, offset, limit, include_result, include_stdout, result_fields, include_ids)
        return execution_output(result, include_diagnostics=include_diagnostics)

    @public_tool(mcp, "script_01-run_project_python")
    def execute_project_python(code: str, timeout_seconds: StrictInt = 60) -> dict:
        if not isinstance(code, str) or not code.strip():
            raise ValueError("code must be nonempty Python source.")
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 600:
            raise ValueError("timeout_seconds must be 1-600.")
        if execute is None:
            raise RuntimeError("The project workspace is not connected.")
        directory = artifact_directory()
        # Same process/document fence and late-result recovery as Rhino scripts.
        # Rhino runs asynchronously after CLI acknowledgement, so this tool must
        # never kill a Python child or remove its cwd when waiting expires.
        result = execute(code, "python", timeout_seconds, working_directory=str(directory))
        result["artifact_dir"] = relative_path(str(directory))
        return result
