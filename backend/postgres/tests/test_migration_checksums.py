"""Offline migration integrity tests; existing history is never rewritten."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from backend.postgres import migrate
from backend.postgres.database import check_runtime, RuntimeValidationError
from backend.postgres.migration_checksums import canonical_checksum, matches_checksum


# Digests recorded when 0001-0005 were originally applied. Intentionally mixed
# LF/CRLF; do not replace them when normalizing source checkouts.
LEGACY_HISTORY = {
    '0001_owner_schema.sql': '7bdecc515e31106650e78e85b53f4652d8ef1e905ceed1097aa9702e0c8448cb',
    '0002_owner_rls.sql': '1c41475c645f91b8c9eb6b109071565ede09eac475bc2e9cf9ac9902ae5fedf3',
    '0003_temporary_conversation_lifecycle.sql': '0edcc4f95817157ab118ec55bb1c81f84c9d780532d57df126f7d7e92aaff709',
    '0004_workspace_import.sql': '9eb781bb2e08516907d95a6619d1977b35182e3c56b70df200f14f303b2322e5',
    '0005_notifications.sql': 'd182a087ed207ebb1e52d80bd07e60f61d74682a816a6e02806d55b7ff160fcc',
}


class MigrationChecksumTests(unittest.TestCase):
    sql = b'-- Synthetic migration\nCREATE TABLE example (id integer);\n'

    def runtime_pool(self, history):
        pool = MagicMock()
        conn = pool.connection.return_value.__enter__.return_value
        role = MagicMock()
        role.fetchone.return_value = {'rolsuper': False, 'rolbypassrls': False}
        denied = MagicMock()
        denied.fetchone.return_value = {'allowed': False}
        conn.execute.side_effect = [role, [{'version': k, 'checksum': v} for k, v in history.items()], denied, denied]
        return pool

    def test_lf_crlf_have_one_canonical_digest_and_both_legacy_digests_validate(self):
        lf = self.sql
        crlf = lf.replace(b'\n', b'\r\n')
        self.assertEqual(canonical_checksum(lf), canonical_checksum(crlf))
        self.assertEqual(canonical_checksum(crlf), sha256(lf).hexdigest())
        for data in (lf, crlf):
            for historical in (lf, crlf):
                with self.subTest(data=data, historical=historical):
                    self.assertTrue(matches_checksum(data, sha256(historical).hexdigest()))

    def test_actual_content_changes_remain_invalid(self):
        variants = [self.sql.replace(b'integer', b'text'), self.sql+b'-- new comment\n',
                    self.sql+b' ', self.sql.rstrip(b'\n'), b'\xef\xbb\xbf'+self.sql,
                    self.sql.replace(b'example (', b'example  (')]
        for changed in variants:
            for stored_bytes in (self.sql, self.sql.replace(b'\n', b'\r\n')):
                self.assertFalse(matches_checksum(changed, sha256(stored_bytes).hexdigest()))
                self.assertFalse(matches_checksum(changed.replace(b'\n', b'\r\n'), sha256(stored_bytes).hexdigest()))

    def test_existing_0001_through_0005_history_and_future_canonical_calculation(self):
        files = dict((path.name, path) for path, _ in migrate.migration_files())
        for name, stored in LEGACY_HISTORY.items():
            data = files[name].read_bytes().replace(b'\r\n', b'\n')
            self.assertTrue(matches_checksum(data, stored), name)
            self.assertTrue(matches_checksum(data.replace(b'\n', b'\r\n'), stored), name)
        for path, digest in migrate.migration_files():
            self.assertEqual(digest, sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest())
        history={path.name:digest for path,digest in migrate.migration_files()}
        history.update(LEGACY_HISTORY)
        check_runtime(self.runtime_pool(history))

    def test_runtime_still_rejects_modified_migration(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'0001_synthetic.sql'
            path.write_bytes(self.sql.replace(b'integer', b'text'))
            pool = self.runtime_pool({path.name: sha256(self.sql).hexdigest()})
            with patch.object(migrate, 'migration_files', return_value=[(path, canonical_checksum(path.read_bytes()))]):
                with self.assertRaises(RuntimeValidationError) as error:
                    check_runtime(pool)
            self.assertEqual(error.exception.code, 'migration_checksum_mismatch')

    def test_runner_accepts_legacy_history_without_reapplying_or_updating_it(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'0001_synthetic.sql'
            path.write_bytes(self.sql)
            prior = sha256(self.sql.replace(b'\n', b'\r\n')).hexdigest()
            conn = MagicMock()
            conn.execute.return_value.fetchone.return_value = (prior,)
            with patch.object(migrate.psycopg, 'connect') as connect, \
                 patch.object(migrate, 'migration_files', return_value=[(path, canonical_checksum(self.sql))]):
                connect.return_value.__enter__.return_value = conn
                migrate.migrate('postgresql://synthetic@localhost/unused')
            statements = [call.args[0] for call in conn.execute.call_args_list]
            self.assertNotIn(self.sql.decode(), statements)
            self.assertFalse(any(s.startswith(('UPDATE ', 'INSERT INTO app.schema_migrations', 'DELETE ')) for s in statements))

    def test_runner_records_only_canonical_hash_for_a_new_fixture_migration(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'0001_synthetic.sql'
            path.write_bytes(self.sql.replace(b'\n', b'\r\n'))
            conn = MagicMock()
            conn.execute.return_value.fetchone.return_value = None
            with patch.object(migrate.psycopg, 'connect') as connect, \
                 patch.object(migrate, 'migration_files', return_value=[(path, canonical_checksum(path.read_bytes()))]):
                connect.return_value.__enter__.return_value = conn
                migrate.migrate('postgresql://synthetic@localhost/unused')
            inserts = [call for call in conn.execute.call_args_list if call.args[0].startswith('INSERT INTO app.schema_migrations')]
            self.assertEqual(inserts[0].args[1], (path.name, sha256(self.sql).hexdigest()))

    def test_runner_rejects_changed_sql_even_with_legacy_crlf_history(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'0001_synthetic.sql'
            path.write_bytes(self.sql+b'-- changed\n')
            conn = MagicMock()
            conn.execute.return_value.fetchone.return_value = (sha256(self.sql.replace(b'\n', b'\r\n')).hexdigest(),)
            with patch.object(migrate.psycopg, 'connect') as connect, \
                 patch.object(migrate, 'migration_files', return_value=[(path, canonical_checksum(path.read_bytes()))]):
                connect.return_value.__enter__.return_value = conn
                with self.assertRaises(RuntimeError):
                    migrate.migrate('postgresql://synthetic@localhost/unused')
            self.assertFalse(any(call.args[0].startswith('INSERT INTO app.schema_migrations') for call in conn.execute.call_args_list))
