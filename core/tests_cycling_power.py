import json
import struct
from datetime import datetime, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from core.alternative import segment_zone_durations
from core.cycling_power import power_zone
from core.fit_reader import parse_fit
from core.garmin_details import lap_data
from core.models import Athlete, GarminActivity, GarminActivitySummary, PolarConnection, TrainingSlot
from core.views.polar_raw import polar_alternative_laps


def garmin_ride():
    return lap_data({
        'summary': dict(activityType='CYCLING', startTimeInSeconds=1000, durationInSeconds=180,
                        distanceInMeters=1200),
        'laps': [dict(startTimeInSeconds=t) for t in (1000, 1060)],
        'samples': [dict(startTimeInSeconds=t, totalDistanceInMeters=d, powerInWatts=w,
                         heartRate=120)
                    for t, d, w in [(1000, 0, 0), (1030, 200, 200), (1060, 400, 180), (1120, 800, 220)]],
    })


class Measurements(SimpleTestCase):
    def test_boundaries(self):
        for limit, zone in zip([110, 150, 180, 210, 240], range(1, 6)):
            self.assertEqual(power_zone(limit, 200), str(zone))
            self.assertEqual(power_zone(limit + 1, 200), str(zone+1))
        self.assertIsNone(power_zone(None, 200))
        self.assertIsNone(power_zone(0, None))
        self.assertEqual(power_zone(0, 200), '1')

    def test_fit_session_cadence_not_power_and_255_valid(self):
        data = bytes((0x40, 0, 0, 18, 0, 4, 5, 1, 0, 19, 1, 2, 20, 2, 0x84, 21, 2, 0x84,
                      0, 2, 95)) + struct.pack('<HH', 255, 560)
        header = bytes((14, 0x10, 0, 0)) + struct.pack('<I', len(data)) + b'.FIT\0\0'
        session = parse_fit(header + data)['session']
        self.assertEqual((session['avg_power'], session['max_power']), (255, 560))

    def test_fit_record_watts_are_bucketed_without_lap_power(self):
        session = bytes((0x40, 0, 0, 18, 0, 1, 5, 1, 0, 0, 2))
        laps = bytes((0x41, 0, 0, 19, 0, 2, 2, 4, 0x86, 7, 4, 0x86))
        records = bytes((0x42, 0, 0, 20, 0, 2, 253, 4, 0x86, 7, 2, 0x84))
        data = session + laps + b''.join(struct.pack('<BII', 1, t, 60000) for t in (100, 160))
        data += records + b''.join(struct.pack('<BIH', 2, t, w) for t, w in [(100, 0), (130, 200), (160, 255)])
        header = bytes((14, 0x10, 0, 0)) + struct.pack('<I', len(data)) + b'.FIT\0\0'
        result = parse_fit(header + data)
        self.assertEqual([(lap['avg_power'], lap['max_power']) for lap in result['laps']], [(100, 200), (255, 255)])

    def test_polar_legacy_and_lap(self):
        for sample in ({'sample-type': 4, 'recording-rate': 1, 'data': '0,200,300'},
                       {'type': 'POWER', 'intervalMillis': 1000, 'values': [0, 200, 300]}):
            laps, _ = polar_alternative_laps(dict(durationMillis=3000, samples=[sample]))
            self.assertAlmostEqual(laps[0]['avg_power'], 500/3)
            self.assertEqual(laps[0]['max_power'], 300)

    def test_indoor_garmin(self):
        data = lap_data({'summary': dict(activityType='INDOOR_CYCLING', startTimeInSeconds=100,
                                        durationInSeconds=600, averagePowerInWatts=165),
                         'laps': [dict(startTimeInSeconds=100, averagePowerInWatts=164, maxPowerInWatts=450)]})
        self.assertEqual(data['laps'][0]['max_power'], 450)
        self.assertEqual(data['activity_metrics']['avg_power'], 165)


class RideTests(TestCase):
    def setUp(self):
        coach = get_user_model().objects.create_user('coach', is_staff=True)
        self.athlete = Athlete.objects.create(name='Bike Rider', owner=coach, gender='X', birth_year=2001,
            garmin_connection_enabled=True, cycling_ftp=200, zone_hr_bpm={'1': 125, '2': 140, '3': 160})
        self.client.force_login(coach)
        self.url = reverse('garmin_type_f_ayc') + f'?athlete={self.athlete.pk}&date=2026-11-14'
        self.start = datetime(2026, 11, 14, 9, tzinfo=timezone.utc)

    def garmin(self):
        return GarminActivitySummary.objects.create(athlete=self.athlete, activity_id='ride',
            activity_start=self.start, activity_date='2026-11-14', distance_m=1200, duration_s=180,
            analysis_data=garmin_ride())

    def preview(self):
        session = self.client.get(self.url).json()['results'][0]
        self.recording = session['start']
        return session['parts'][0]

    def assign(self, basis='power'):
        return self.client.post(self.url, dict(action='ride_zones', zone_basis=basis, start=self.recording)).json()

    def test_garmin_preview_save_and_change_ftp(self):
        self.garmin()
        part = self.preview()
        self.assertAlmostEqual(part['cycling']['average'], 500/3)
        self.assertEqual([lap['max_power'] for lap in part['alternative_laps']], [200, 220])
        data = self.assign()
        self.assertTrue(data['ok'], data)
        self.assertEqual(self.preview()['f_checked_preview']['zone_basis'], 'power')
        save = reverse('slot_modal', args=[2026, 11, 14, 1])+f'?athlete={self.athlete.pk}&source=athlete_year'
        response = self.client.post(save, dict(alt_text=data['fields']['alt'], watch_origin='watch_f',
            watch_fields='alternative_replace', watch_validation=data['validation'], watch_loads=json.dumps(data['watch_loads'])))
        self.assertEqual(response.status_code, 200, response.content[:300])
        segment = TrainingSlot.objects.get(athlete=self.athlete).segments.get(type='ALT')
        self.assertEqual(segment_zone_durations(segment, None), [('1', 60), ('4', 120)])
        self.assertEqual(segment.watch_alternative_data['laps'][0]['avg_power'], 100)
        self.athlete.cycling_ftp = None
        self.athlete.save()
        self.assertNotIn('f_checked_preview', self.preview())
        self.assertFalse(self.assign()['ok'])
        self.assertEqual(self.assign('hr')['watch_loads'][0]['alt_laps'][0]['zone'], '2')

    def test_coros_missing_lap_never_filled_from_summary(self):
        self.athlete.coros_connection_enabled = True
        self.athlete.save()
        activity = GarminActivity.objects.create(athlete=self.athlete, original_filename='bike.fit',
            activity_start=self.start, parsed_data=dict(power_fields_v2=True, coros_mcp_label='42',
            session=dict(sport='CYCLING', avg_power=180), total_elapsed_s=120,
            laps=[dict(elapsed_time=60, avg_power=0, max_power=20), dict(elapsed_time=60)]))
        self.assertEqual(self.preview()['cycling']['average'], 180)
        self.assertFalse(self.assign()['ok'])
        activity.parsed_data['laps'][1]['avg_power'] = 300
        activity.save()
        self.assertTrue(self.preview()['cycling']['power_ready'])
        self.assertEqual([l['zone'] for l in self.assign()['watch_loads'][0]['alt_laps']], ['1', '6'])

    def test_polar_v4(self):
        self.athlete.polar_enabled = True
        self.athlete.save()
        user = get_user_model().objects.create_user('bike.rider', first_name='Bike', last_name='Rider')
        PolarConnection.objects.create(user=user, member_id='bike', v4_access_token='fake')
        self.client.force_login(user)
        session = dict(startTime='2026-11-14T11:00:00', sport=dict(name='Indoor Cycling'), exercises=[dict(
            laps=dict(manualLaps=[dict(durationMillis=60000), dict(durationMillis=60000)]),
            samples=dict(samples=[dict(type='POWER', intervalMillis=30000, values=[0, 200, 200, 300])]))])
        with patch('core.views.coach._polar_v4_sessions_for_day', return_value=([session], '')):
            self.assertEqual(self.preview()['cycling']['average'], 175)
            data = self.assign()
            self.assertEqual([lap['zone'] for lap in data['watch_loads'][0]['alt_laps']], ['1', '6'])

    def test_ftp_settings(self):
        url = reverse('coach_athlete_edit', args=[self.athlete.pk])
        form = dict(name=self.athlete.name, gender='X', birth_year=2001, zone_method='manual',
                    z1_pace='6:00', z2_pace='5:30', z3_pace='5:00', z4_pace='4:30', z5_pace='4:00')
        self.assertContains(self.client.get(url), 'Cycling FTP')
        for value, expected in [('250', 250), ('-1', 250), ('', None)]:
            self.client.post(url, dict(form, cycling_ftp=value))
            self.athlete.refresh_from_db()
            self.assertEqual(self.athlete.cycling_ftp, expected)
