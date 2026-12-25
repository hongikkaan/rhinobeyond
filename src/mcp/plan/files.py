"""Project file catalog and private model locations keyed by filename."""
from __future__ import annotations

import ntpath
import uuid


class ProjectFilesStore:
    def _plan_file_references(self, connection, file_name):
        if not isinstance(file_name, list) or not all(isinstance(n, str) and n.strip() for n in file_name):
            raise ValueError('file_name must be an array of nonempty filenames.')

        # Keep the first Windows name match as the shared cursor advances.
        rows = self._project_file_rows(connection)
        by_key = {}
        references = []
        for requested in file_name:
            name = self._clean_file_name(requested)
            key = ntpath.normcase(name)
            if key not in by_key:
                for row_key, row in rows:
                    by_key.setdefault(row_key, row)
                    if row_key == key:
                        break
            references.append(self._registered_file_name(name, by_key.get(key)))
        return list(dict.fromkeys(references))

    @staticmethod
    def _write_plan_files(connection, plan_id, file_names):
        connection.execute('DELETE FROM generation_plan_files WHERE plan_id=?', (plan_id,))
        connection.executemany('INSERT INTO generation_plan_files(plan_id,file_name,position) VALUES(?,?,?)',
                               [(plan_id, name, i) for i, name in enumerate(file_names)])

    def _legacy_project_file_reference(self, connection, file_name='', *, model_path=''):
        if not isinstance(file_name, str):
            raise ValueError('file_name must be a filename string.')
        file_name = file_name.strip()
        if model_path:
            model_path = self._component_model_path(model_path)
            file_name = ntpath.basename(model_path)
            match = connection.execute('SELECT file_id FROM _project_file_locations WHERE model_path=?', (model_path,)).fetchone()
            if match:
                return match[0]
        if not file_name:
            return None
        if file_name in {'.','..'} or any(c in file_name for c in ('/', chr(92), ':')):
            raise ValueError('file_name must contain only the filename; use project_file_id for an existing file.')
        where = 'f.file_name=? COLLATE NOCASE'
        if model_path:
            # An unbound legacy record can acquire this model's normalized path.
            where += ' AND NOT EXISTS (SELECT 1 FROM _project_file_locations l WHERE l.file_id=f.file_id)'
        rows = connection.execute(f'SELECT f.file_id FROM project_files f WHERE {where} ORDER BY f.file_id',
                                  (file_name,)).fetchall()
        if len(rows) > 1:
            raise ValueError('Several project files have this name; select a project_file_id.')
        file_id = rows[0][0] if rows else str(uuid.uuid4())
        if not rows:
            connection.execute('INSERT INTO project_files(file_id,file_name) VALUES(?,?)', (file_id,file_name))
        if model_path:
            connection.execute('INSERT INTO _project_file_locations(file_id,model_path) VALUES(?,?)',(file_id,model_path))
        return file_id

    @staticmethod
    def _clean_file_name(file_name):
        if not isinstance(file_name, str):
            raise ValueError('file_name must be a filename string.')
        name = file_name.strip()
        if name in {'.', '..'} or any(c in name for c in ('/', chr(92), ':')):
            raise ValueError('file_name must contain only the filename.')
        return name

    @staticmethod
    def _project_file_rows(connection):
        # SQLite NOCASE folds ASCII only; use the same Windows casing rule
        # that the migration uses, while storing one canonical display spelling.
        for row in connection.execute('SELECT file_name,description,registered FROM project_files'):
            yield ntpath.normcase(row['file_name']), row

    def _find_project_file(self, connection, name):
        key = ntpath.normcase(name)
        return next((row for row_key, row in self._project_file_rows(connection) if row_key == key), None)

    @staticmethod
    def _registered_file_name(name, row):
        if row is None or not row['registered']:
            raise ValueError(f'Project file {name!r} is not registered. Register it before selecting it.')
        return row['file_name']

    def _project_file_reference(self, connection, file_name='', *, model_path=''):
        if model_path:
            model_path = self._component_model_path(model_path)
            name = self._clean_file_name(ntpath.basename(model_path))
        else:
            name = self._clean_file_name(file_name)
            if not name:
                return None
        row = self._find_project_file(connection, name)
        if not model_path:
            return self._registered_file_name(name, row)
        if row is None:
            connection.execute('INSERT INTO project_files(file_name,registered) VALUES(?,0)', (name,))
        else:
            name = row['file_name']
        current = connection.execute('SELECT model_path FROM _project_file_locations WHERE file_name=?', (name,)).fetchone()
        if current is None:
            connection.execute('INSERT INTO _project_file_locations(file_name,model_path) VALUES(?,?)', (name, model_path))
        elif ntpath.normcase(current['model_path']) != ntpath.normcase(model_path):
            raise ValueError(f'Project filename {name!r} already identifies {current["model_path"]}; cannot link {model_path}.')
        return name

    def upsert_project_file(self, file_name, description=None):
        name = self._clean_file_name(file_name)
        if not name:
            raise ValueError('file_name must not be empty.')
        if description is not None and not isinstance(description, str):
            raise ValueError('description must be a string or null.')
        with self._connect() as connection:
            connection.execute('BEGIN IMMEDIATE')
            row = self._find_project_file(connection, name)
            if row is None:
                description = description or None
                connection.execute('INSERT INTO project_files(file_name,description,registered) VALUES(?,?,1)', (name,description))
            else:
                name = row['file_name']
                description = row['description'] if description is None else description or None
                connection.execute('UPDATE project_files SET description=?,registered=1 WHERE file_name=?', (description,name))
        return dict(file_name=name, description=description)

    def list_project_files(self, limit=50, offset=0):
        if type(limit) is not int or not 1 <= limit <= 500 or type(offset) is not int or offset < 0:
            raise ValueError('limit must be 1–500 and offset must be nonnegative integers.')
        with self._connect() as connection:
            connection.execute('BEGIN')
            total = connection.execute('SELECT COUNT(*) FROM project_files WHERE registered=1').fetchone()[0]
            files = [dict(row) for row in connection.execute('SELECT file_name,description FROM project_files WHERE registered=1 ORDER BY file_name COLLATE NOCASE,file_name LIMIT ? OFFSET ?', (limit,offset))]
        return dict(files=files,total=total,limit=limit,offset=offset,truncated=offset+len(files)<total)
