"""Offline importer tests. SQL execution belongs to the disposable PG suite."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4
import sqlite3

from backend.postgres import import_sqlite as importer
from backend.postgres.import_payloads import archived_envelope
from backend.postgres.tests.import_fixture import fixture


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.folder=self.enterContext(TemporaryDirectory())
        self.path=Path(self.folder)/'original.sqlite3';self.ids=fixture(self.path)
        self.owner=uuid4()

    def manifest(self):
        conn=MagicMock();conn.execute.return_value.fetchone.return_value={'rolsuper':False,'rolbypassrls':False}
        context=MagicMock();context.__enter__.return_value=conn
        with patch.object(importer,'verify_identity',return_value={'id':str(self.owner),'email':'demo@example.test'}), \
             patch.object(importer,'connection',return_value=context), \
             patch.object(importer,'target_configuration',return_value='synthetic-project'), \
             patch.object(importer,'migration_state',return_value={'applied':{'0001':'hash'},'required_import_migration':'migration-hash'}), \
             patch.object(importer,'destination_state',return_value={'sha256':'baseline','counts':{'workspace_imports':0}}):
            return importer.inspect(self.path,self.owner,'demo@example.test','runtime','admin')

    def test_read_only_source_scope_and_hash(self):
        before=self.path.read_bytes();source=importer.read_source(self.path)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(len(source['rows']['items']),2)
        self.assertEqual(len(source['rows']['conversations']),1)
        self.assertEqual(source['excluded_temporary_ids'],[self.ids['temporary']])
        self.assertEqual(len(source['rows']['recurrence_marks']),3)
        self.assertIsNotNone(source['rows']['recurrence_marks'][1]['deleted_at'])
        self.assertNotIn('calendar_accounts',source['rows'])

    def test_manifest_contains_no_workspace_content_or_credentials(self):
        manifest=self.manifest();text=json.dumps(manifest)
        self.assertNotIn('Original capture',text)
        self.assertNotIn('DO-NOT-IMPORT',text)
        self.assertNotIn('Historical user',text)
        self.assertEqual(manifest['proposed_counts']['items'],2)
        self.assertIn('calendar_accounts',manifest['deferred'])
        self.assertEqual(len(manifest['excluded_temporary_ids']),1)

    def test_id_mapping_preserves_text_and_rewrites_known_references(self):
        source=importer.read_source(self.path);mapper=importer.initial_mapping(source,uuid4())
        value=mapper.rewrite({'item_id':1,'text':'item_id 1 stays text',
            'after':{'id':1,'capture_id':1},'controls':[{'id':'old'}]},'items')
        self.assertEqual(value['item_id'],mapper.maps['items']['1'])
        self.assertEqual(value['after']['capture_id'],mapper.maps['captures']['1'])
        self.assertEqual(value['text'],'item_id 1 stays text')
        self.assertEqual(value['controls'],[])
        self.assertEqual(mapper.reference('chat_turns',self.ids['user'],'resolved_by'),mapper.maps['chat_turns'][self.ids['turn']])

    def test_missing_historical_target_is_reported_not_guessed(self):
        mapper=importer.initial_mapping(importer.read_source(self.path),uuid4())
        result=mapper.rewrite({'resource_id':99999},'items')
        self.assertIsNone(result['resource_id']);self.assertEqual(len(mapper.warnings),1)

    def test_archived_controls_and_retry_are_inert(self):
        envelope=archived_envelope({'blocks':[{'type':'interaction','status':'pending','controls':[1]},
            {'type':'action_result','controls':[2]},{'type':'error','retryable':True}]})
        self.assertEqual(envelope['blocks'][0]['status'],'cancelled')
        self.assertEqual(envelope['blocks'][0]['controls'],[])
        self.assertEqual(envelope['blocks'][1]['controls'],[])
        self.assertFalse(envelope['blocks'][2]['retryable'])

    def test_apply_requires_all_confirmation_inputs_before_connection(self):
        manifest=self.manifest()
        with patch.object(importer,'connection') as connect, patch.object(importer,'target_configuration',return_value='synthetic-project'):
            for owner,hash_,ack in [(uuid4(),manifest['source']['sha256'],True),
                (self.owner,'wrong',True),(self.owner,manifest['source']['sha256'],False)]:
                with self.assertRaises(importer.ImportRefused):importer.apply(manifest,owner,hash_,ack,'runtime','admin')
            connect.assert_not_called()

    def test_source_change_is_rejected_before_any_destination_connection(self):
        manifest=self.manifest()
        with closing(sqlite3.connect(self.path)) as conn,conn:
            conn.execute("UPDATE items SET title='Changed after review' WHERE id=1")
        with patch.object(importer,'connection') as connect, patch.object(importer,'target_configuration',return_value='synthetic-project'):
            with self.assertRaises(importer.ImportRefused):
                importer.apply(manifest,self.owner,manifest['source']['sha256'],True,'runtime','admin')
            connect.assert_not_called()

    def test_unknown_schema_and_unstable_source_are_rejected(self):
        with closing(sqlite3.connect(self.path)) as conn,conn:conn.execute('ALTER TABLE captures RENAME COLUMN text TO unsupported_text')
        with self.assertRaises(importer.ImportRefused):importer.read_source(self.path)
        Path(str(self.path)+'-wal').write_bytes(b'unstable')
        with self.assertRaises(importer.ImportRefused):importer.read_source(self.path)

    def test_mocked_adapter_exercises_complete_record_and_snapshot_mapping(self):
        source=importer.read_source(self.path);manifest=self.manifest();saved={};counters={}
        conn=MagicMock()
        with closing(sqlite3.connect(self.path)) as sqlite:
            columns={t:{r[1] for r in sqlite.execute('PRAGMA table_info('+t+')')} for t in importer.ORDER}
        columns['conversations'].add('archived_import_id')
        def execute(query,params):
            result=MagicMock();values=[{'column_name':c} for c in columns[params[1]]]
            result.fetchall.return_value=values;result.__iter__.return_value=iter(values)
            return result
        conn.execute.side_effect=execute
        def insert(_conn,table,fields):
            row={k:v.obj if hasattr(v,'obj') else v for k,v in fields.items()}
            if table in importer.NUMERIC:
                counters[table]=counters.get(table,1000)+1;row['id']=counters[table]
            saved.setdefault(table,[]).append(row)
            return row
        with patch.object(importer,'insert',side_effect=insert):mapper=importer.import_rows(conn,source,manifest,self.owner)
        task=saved['items'][0]
        self.assertEqual(task['capture_id'],saved['captures'][0]['id'])
        self.assertEqual(saved['recurrence_marks'][0]['rule_id'],saved['recurrence_rules'][0]['id'])
        self.assertEqual(saved['recurrence_marks'][1]['occurrence_date'],'2026-02-28')
        self.assertIsNotNone(saved['recurrence_marks'][1]['deleted_at'])
        self.assertEqual(saved['agent_actions'][0]['result']['after']['id'],task['id'])
        self.assertEqual(saved['agent_interactions'][0]['resolved_by'],saved['chat_turns'][0]['id'])
        self.assertEqual(len(saved['conversations']),1)
        self.assertEqual(str(saved['conversations'][0]['archived_import_id']),manifest['manifest_id'])
        self.assertEqual(len(saved['workspace_import_archive']),sum(len(rows) for rows in source['rows'].values()))
        self.assertNotEqual(mapper.maps['items']['1'],1)
        self.assertNotIn('calendar_accounts',saved)
