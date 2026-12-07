"""Extraction semantic contracts: synthetic images and mocked vision, no database."""
import base64
import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from backend.api import screenshot_import as screenshot


def event(**changes):
    return dict(kind='event', title='Christmas Day', description=None, location=None,
        due_date=None, due_time=None, start_date='2026-12-25', end_date=None,
        start_time=None, end_time=None, all_day=False, timezone=None,
        source_text='Fri 25 Christmas Day', warnings=[], **changes)


class ScreenshotInterpretationTests(unittest.TestCase):
    def parse(self, **changes):
        values = event(); values.update(changes)
        return screenshot.Suggestion.model_validate(values).model_dump(mode='json')

    def test_time_format_is_server_owned_and_not_requested_from_the_model(self):
        for configured, expected in [('12h', '12h'), ('24h', '24h'), ('invalid', '12h')]:
            with self.subTest(configured=configured), patch.object(screenshot, 'OpenAI') as vision, \
                 patch.object(screenshot, 'load_dotenv'), patch.object(screenshot, 'normalized_image', return_value='synthetic'), \
                 patch.dict(os.environ, {'OPENAI_API_KEY': 'synthetic-key', 'SCREENSHOT_TIME_FORMAT': configured}):
                vision.return_value.__enter__.return_value.responses.create.return_value = SimpleNamespace(
                    status='completed', output_text=json.dumps({'suggestions': [], 'warnings': []}))
                result = screenshot.extract_screenshot(screenshot.ScreenshotRequest(image_base64='synthetic'), 'UTC')
                self.assertEqual(result.time_format, expected)
                request = vision.return_value.__enter__.return_value.responses.create.call_args.kwargs
                self.assertNotIn('time_format', request['text']['format']['schema']['properties'])
                self.assertEqual(screenshot.ExtractionResult.model_validate(result.model_dump()).time_format, expected)

    def test_context_supported_holiday_is_inferred_all_day_without_fabricated_times(self):
        row = self.parse(time_interpretation='inferred_all_day', warnings=['December 2026 calendar labels this holiday.'])
        self.assertTrue(row['all_day'])
        self.assertEqual(row['start_date'], '2026-12-25')
        self.assertEqual(row['end_date'], '2026-12-25')
        self.assertIn('all_day', row['inferred_fields'])
        self.assertIsNone(row['start_time']); self.assertIsNone(row['end_time'])

    def test_absent_times_are_not_evidence_even_for_a_holiday_named_appointment(self):
        for title in ('Appointment Friday', 'Shift Friday', 'Christmas party', 'Christmas Day'):
            with self.subTest(title=title):
                row = self.parse(title=title)
                self.assertEqual(row['time_interpretation'], 'unresolved')
                self.assertFalse(row['all_day'])

    def test_timed_range_and_partial_time_are_never_discarded_by_inference(self):
        row = self.parse(title='Meeting Friday', start_time='15:00', end_time='16:00',
            all_day=True, time_interpretation='inferred_all_day')
        self.assertEqual(row['time_interpretation'], 'timed'); self.assertFalse(row['all_day'])
        self.assertEqual((row['start_time'], row['end_time']), ('15:00', '16:00'))
        partial = self.parse(start_time='15:00', time_interpretation='inferred_all_day')
        self.assertEqual(partial['time_interpretation'], 'unresolved')
        self.assertFalse(partial['all_day']); self.assertIsNone(partial['end_time'])

    def test_explicit_and_legacy_all_day_are_not_labelled_inferred(self):
        for metadata in ({}, {'time_interpretation': 'explicit_all_day'}):
            row = self.parse(all_day=True, **metadata)
            self.assertEqual(row['time_interpretation'], 'explicit_all_day')
            self.assertNotIn('all_day', row['inferred_fields'])
        contradictory = self.parse(all_day=True, time_interpretation='unresolved')
        self.assertFalse(contradictory['all_day'])
        self.assertEqual(contradictory['time_interpretation'], 'unresolved')

    def test_inference_cannot_establish_a_missing_date_or_year(self):
        row = self.parse(start_date=None, end_date=None, time_interpretation='inferred_all_day')
        self.assertIsNone(row['start_date']); self.assertIsNone(row['end_date'])
        dated = self.parse(time_interpretation='inferred_all_day', inferred_fields=['start_date'],
            warnings=['Year inferred using supplied local now.'])
        self.assertIn('start_date', dated['inferred_fields'])
        self.assertEqual(dated['warnings'], ['Year inferred using supplied local now.'])

    def test_shared_extraction_normalizes_mixed_model_output_and_passes_context(self):
        output = io.BytesIO(); Image.new('RGB', (10, 10), 'white').save(output, 'PNG')
        holiday = event(); holiday.update(time_interpretation='inferred_all_day', warnings=['Day observance in December 2026.'])
        meeting = event(); meeting.update(title='Meeting', start_time='15:00', end_time='16:00')
        shift = event(); shift.update(title='Shift Friday')
        explicit = event(); explicit.update(title='Campus closure', all_day=True, time_interpretation='explicit_all_day')
        with patch.object(screenshot, 'OpenAI') as vision, patch.object(screenshot, 'load_dotenv'), \
             patch.dict(os.environ, {'OPENAI_API_KEY': 'synthetic-key'}):
            vision.return_value.__enter__.return_value.responses.create.return_value = SimpleNamespace(status='completed',
                output_text=json.dumps({'suggestions': [holiday, meeting, shift, explicit], 'warnings': []}))
            result = screenshot.extract_screenshot(screenshot.ScreenshotRequest(
                image_base64=base64.b64encode(output.getvalue()).decode(), context='December 2026'), 'America/New_York')
            request = vision.return_value.__enter__.return_value.responses.create.call_args.kwargs
        self.assertEqual([row.time_interpretation for row in result.suggestions],
            ['inferred_all_day', 'timed', 'unresolved', 'explicit_all_day'])
        self.assertIn('December 2026', request['input'][0]['content'][0]['text'])
        self.assertIn('positive', request['instructions'])
        self.assertIn('unresolved dates stay null', request['instructions'])
        self.assertIn('time_interpretation', request['text']['format']['schema']['$defs']['Suggestion']['properties'])
