"""Locate and read retained execution evidence by request ID.

Locators record only sessions this adapter actually attached. Recovery never
discovers arbitrary project folders, starts a worker, or sends a Rhino command.
"""
from pathlib import Path
import re

from retained_records import recovery_locations, retained_schema


_TOKEN = re.compile(r"[0-9a-f]{32}\Z")


def retained_locations(binding):
    from project import connection_paths, STORAGE_PROTOCOL
    if (not isinstance(binding, dict) or not retained_schema(binding, 'project')
            or binding.get('storage_protocol') != STORAGE_PROTOCOL
            or type(binding.get('pid')) is not int or binding['pid'] <= 0
            or not str(binding.get('process_start_ticks', '')).isascii()
            or not str(binding.get('process_start_ticks', '')).isdecimal()
            or not 0 < int(binding['process_start_ticks']) <= 0x7FFFFFFFFFFFFFFF
            or str(int(binding['process_start_ticks'])) != str(binding['process_start_ticks'])
            or not str(binding.get('document_serial', '')).isascii()
            or not str(binding.get('document_serial', '')).isdecimal()
            or not 0 < int(binding['document_serial']) <= 0xFFFFFFFF):
        raise ValueError('Retained execution binding has an invalid native identity.')
    locations = connection_paths(binding['model_path'], binding['label'], binding['token'], recovery=True)
    return recovery_locations(binding, locations)


def read_bound_execution(binding, arguments, *, operation_id=None):
    """Validate the old generation, including invalidated ready state, read only."""
    arguments = dict(arguments)
    include_diagnostics = arguments.pop('include_diagnostics', False)
    if type(include_diagnostics) is not bool:
        raise ValueError('include_diagnostics must be a boolean.')
    locations = retained_locations(binding)
    from project import read_json, STORAGE_PROTOCOL
    from rhinobeyond.script.output import execution_output
    from rhinocode import RhinocodeExecution
    from process_identity import process_identity_alive
    current = read_json(locations['ready_path'])
    if (not retained_schema(current, 'project') or current.get('storage_protocol') != STORAGE_PROTOCOL
            or current.get('token') != binding['token'] or current.get('label') != binding['label']
            or current.get('pid') != binding['pid']
            or str(current.get('process_start_ticks')) != str(binding['process_start_ticks'])
            or str(current.get('document_serial')) != str(binding['document_serial'])
            or Path(str(current.get('model_path', ''))).resolve() != Path(binding['model_path']).resolve()):
        raise ValueError('Retained execution target changed; no result can be attributed to this binding.')
    if retained_locations(current) != locations:
        raise ValueError("Retained execution storage changed.")
    result = RhinocodeExecution(binding, locations).get_execution(**arguments)
    if operation_id is not None and result.get('operation_id') != operation_id:
        raise ValueError('Retained execution does not match the current operation.')
    result['target_identity'] = {key: binding[key] for key in
                                 ('pid', 'process_start_ticks', 'document_serial', 'model_path')}
    result['rhino_process_alive'] = process_identity_alive(binding)
    return execution_output(result, include_diagnostics=include_diagnostics)


class ExecutionRecoveryStore:
    def __init__(self, data):
        self.directory = Path(data).absolute() / 'execution-locators'

    def remember(self, binding, *, connection_id):
        if binding.get("schema") != "rhinobeyond-project":
            raise ValueError("Only a current session may publish a new execution locator.")
        retained_locations(binding)
        from project import write_json
        from storage_cleanup import plain_descendant
        path = plain_descendant(self.directory / (binding['token'] + '.json'), self.directory.parent)
        self.directory.mkdir(parents=True, exist_ok=True)
        record = dict(schema='rhinobeyond-execution-locator', version=1, binding=dict(binding),
                      connection_id=connection_id)
        write_json(path, record)

    def find_binding(self, request, *, connection_id):
        if not isinstance(request, str) or not _TOKEN.fullmatch(request):
            raise ValueError('script_03-get_execution tool requires the exact returned request_id.')
        from project import read_json
        from rhinocode import RhinocodeExecution
        from storage_cleanup import plain_descendant
        matches = []
        for path in self.directory.glob('*.json'):
            if not _TOKEN.fullmatch(path.stem):
                continue
            try:
                plain_descendant(path, self.directory.parent)
                record = read_json(path)
                if (not retained_schema(record, 'execution-locator') or type(record.get('version')) is not int
                        or record['version'] != 1 or record.get('connection_id') != connection_id):
                    continue
                binding = record.get('binding')
                locations = retained_locations(binding)
                if binding['token'] != path.stem:
                    continue
            except (OSError, ValueError, KeyError, TypeError):
                continue  # An unrelated stale locator cannot select a different target.
            if RhinocodeExecution(binding, locations).has_execution(request):
                matches.append(binding)
        if len(matches) != 1:
            raise ValueError('No unique retained session matches request_id; the result may have been cleaned up.')
        return matches[0]
