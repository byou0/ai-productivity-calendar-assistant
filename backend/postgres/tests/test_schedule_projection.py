"""Deterministic projection parity for PostgreSQL JSONB and SQLite JSON text."""
from datetime import date,datetime,timezone
import json
import unittest
from unittest.mock import patch
from backend.recurrence_schemas import Schedule
from backend.services.recurrence_projection import describe_state,history_state
from backend import recurrence


class ScheduleProjectionTests(unittest.TestCase):
    def test_jsonb_and_sqlite_schedule_projection_are_equivalent(self):
        for frequency,extra in [('daily',{}),('weekly',{}),('weekdays',{'weekdays':[0,2,4]}),('monthly',{'day_of_month':31})]:
            with self.subTest(frequency=frequency),patch('backend.recurrence.now',return_value=datetime(2026,12,4,12,tzinfo=timezone.utc)):
                schedule=Schedule(frequency=frequency,start_date='2026-12-05',timezone='America/New_York',**extra)
                row={'id':1,'title':'Synthetic','description':None,'revision':'r','schedule':schedule.model_dump(mode='json'),'paused':False}
                rule={'id':'rule','schedule':row['schedule'],'valid_from':'2026-12-05T05:00:00+00:00','valid_until':None}
                pg=describe_state('routine',row,[rule],[])
                sqlite=describe_state('routine',{**row,'schedule':schedule.model_dump_json()},[{**rule,'schedule':schedule.model_dump_json()}],[])
                self.assertEqual(pg,sqlite)

    def test_monthly_clamping_preserves_anchor(self):
        for year,day,expected in [(2027,29,28),(2027,30,28),(2027,31,28),(2028,29,29),(2028,30,29),(2028,31,29)]:
            with self.subTest(year=year,day=day):
                rule=Schedule(frequency='monthly',start_date=date(year,1,1),day_of_month=day,timezone='UTC')
                dates=list(recurrence.dates(rule,date(year,2,1),date(year,3,31)))
                self.assertEqual(dates,[date(year,2,expected),date(year,3,day)])

    def test_dst_gap_and_fold(self):
        rule=Schedule(frequency='daily',start_date='2026-01-01',scheduled_time='02:30',timezone='America/New_York')
        self.assertEqual(recurrence.occurrence(rule,date(2026,3,8)),datetime(2026,3,8,7,30,tzinfo=timezone.utc))
        rule=rule.model_copy(update={'scheduled_time':__import__('datetime').time(1,30)})
        self.assertEqual(recurrence.occurrence(rule,date(2026,11,1)),datetime(2026,11,1,5,30,tzinfo=timezone.utc))

    def test_passive_elapsed_and_paused_schedule(self):
        row={'id':1,'title':'Synthetic','description':None,'revision':'r','schedule':None,'paused':False}
        marks=[{'id':'m','rule_id':None,'occurrence_date':None,'status':'completed','marked_at':'2026-12-01T12:00:00+00:00','deleted_at':None}]
        with patch('backend.recurrence.now',return_value=datetime(2026,12,4,12,tzinfo=timezone.utc)):
            result=describe_state('routine',row,[],marks)
            self.assertEqual(result['elapsed_seconds'],3*86400)
            self.assertIsNone(result['outstanding'])
            self.assertEqual(len(history_state('routine',1,[],marks,date(2026,12,1),date(2026,12,4))),1)
