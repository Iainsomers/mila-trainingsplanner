from datetime import timedelta
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.utils import timezone
from core.models import Athlete,TrainingPlan,TrainingSlot,TrainingSegment,PlanMembership,CoachAccess
from core.segment_order import DEFAULT_SEGMENT_ORDER,normalize_segment_order


class SegmentOrderTests(TestCase):
    def setUp(self):
        self.coach=get_user_model().objects.create_user(username='order-coach',is_staff=True)
        self.athlete=Athlete.objects.create(owner=self.coach,name='Order Athlete',birth_year=2000,gender='X')
        self.plan=TrainingPlan.objects.create(owner=self.coach,name='Order trainer',plan_kind=TrainingPlan.PLAN_KIND_TRAINER)
        PlanMembership.objects.create(plan=self.plan,athlete=self.athlete)
        self.day=timezone.localdate()
        self.client.force_login(self.coach)
        self.custom=['CORE2','WU','CORE','MOB','CD','SPR','ALT']
        self.data={'plan':self.plan.id,'wu_text':'1000m z1','mob_text':'Drills','core2_text':'Squats 3x10',
                   'sprint_text':'4x60m z6','core_text':'2*1000m z2 + 3*200m z3','alt_text':"10' z1",'cd_text':'500m z1'}

    def url(self,index=1):
        return f'/slot-modal/{self.day.year}/{self.day.month}/{self.day.day}/{index}/'

    def test_mobile_individual_plans_layout_is_opt_in(self):
        query = {"athletes": self.athlete.pk, "start": self.day.isoformat()}
        self.assertNotContains(self.client.get("/flex-planner/", query), "data-flex-mobile-planner")
        settings = self.client.get("/settings/")
        self.assertContains(settings, "Use daycards in individual plans")
        self.assertFalse(settings.context["individual_plans_day_cards"])
        self.assertEqual(self.client.post("/settings/", {"action": "save_mobile_layout", "individual_plans_mobile_layout": "day_cards"}).status_code, 302)
        planner = self.client.get("/flex-planner/", query)
        self.assertContains(planner, "data-flex-mobile-planner")
        self.assertContains(planner, 'class="flex-table"')
        self.assertEqual(self.client.post("/settings/", {"action": "save_mobile_layout"}).status_code, 302)
        self.assertNotContains(self.client.get("/flex-planner/", query), "data-flex-mobile-planner")

    def test_default_order_in_form_and_existing_display_without_metadata(self):
        response=self.client.get(self.url(),{'plan':self.plan.id})
        self.assertEqual(response.context['segment_order_value'],','.join(DEFAULT_SEGMENT_ORDER))
        html=response.content.decode()
        names=['wu_text','mob_text','core2_text','sprint_text','core_text','alt_text','cd_text']
        self.assertEqual([html.index('name="'+n+'"') for n in names],sorted(html.index('name="'+n+'"') for n in names))
        slot=TrainingSlot.objects.create(plan=self.plan,date=self.day,slot_index=1)
        for index,kind in enumerate(reversed(DEFAULT_SEGMENT_ORDER)):
            slot.segments.create(type=kind,text=kind,order=index)
        self.assertEqual([s.type for s in slot.display_segments],DEFAULT_SEGMENT_ORDER)

    def test_main_pace_in_general_individual_and_diary(self):
        from core.views.calendar import _annotate_slot_segment_display_times, _clone_slot_for_display

        self.athlete.zone_speed_mps = {"2": 1000 / 210}
        self.athlete.save(update_fields=["zone_speed_mps"])
        other = Athlete.objects.create(owner=self.coach, name="Other Athlete", birth_year=2000,
                                       gender="X", zone_speed_mps={"2": 1000 / 230})
        PlanMembership.objects.create(plan=self.plan, athlete=other)
        general = self.client.get(self.url(), {"plan": self.plan.pk})
        self.assertContains(general, "Adjust speed")
        self.assertAlmostEqual(general.context["main_pace_ranges"]["2"][0], 210)
        self.assertAlmostEqual(general.context["main_pace_ranges"]["2"][1], 230)
        data = {"plan": self.plan.pk, "core_text": "10km z2", "main_pace_adjustments": '{"2":10}'}
        saved = self.client.post(self.url(), data)
        self.assertContains(saved, "36:40")
        self.assertContains(saved, "40:00")
        shared = TrainingSlot.objects.get(plan=self.plan, date=self.day, athlete=None)
        self.assertEqual(shared.main_pace_adjustments, {"2": 10})
        self.assertEqual(self.client.post(self.url(2), {"plan": self.plan.pk, "core_text": "10km z2"}).status_code, 200)
        self.assertEqual(TrainingSlot.objects.get(plan=self.plan, date=self.day, slot_index=2).main_pace_adjustments, {})
        clone = _annotate_slot_segment_display_times(_clone_slot_for_display(shared), self.athlete)
        self.assertIn("36:40", clone.display_segments[0].display_text)
        self.assertIn("3:40 min/km", clone.display_segments[0].display_text)
        individual = {"source": "flex", "athlete": self.athlete.pk}
        self.assertContains(self.client.get(self.url(), {**individual, "plan": self.plan.pk}), "Adjust speed")
        self.assertEqual(self.client.post(self.url(), {**data, **individual, "main_pace_adjustments": '{"2":-5}'}).status_code, 200)
        self.assertEqual(TrainingSlot.objects.get(athlete=self.athlete, date=self.day).main_pace_adjustments, {"2": -5})
        shared.refresh_from_db()
        self.assertEqual(shared.main_pace_adjustments, {"2": 10})
        diary = self.client.get(self.url(), {"source": "athlete_year", "athlete": self.athlete.pk})
        self.assertNotContains(diary, "data-adjust-main-pace")

    def test_standard_main_input_is_available_by_default_in_coach_planners(self):
        general = {"plan": self.plan.pk}
        individual = {**general, "source": "flex", "athlete": self.athlete.pk}
        self.assertNotContains(self.client.get("/settings/"), "Add standardized input")
        for query in (general, individual):
            response = self.client.get(self.url(), query)
            self.assertContains(response, ">Standard input</button>", count=2)
            self.assertContains(response, 'data-standard-input="alt_text"')
        self.assertNotContains(self.client.get(self.url(), {**individual, "source": "athlete_year"}),
                               ">Standard input</button>")

    def test_standard_alternative_saves_cycling_and_xt_with_zone_minutes(self):
        from core.alternative import segment_zone_durations

        cycling = "Cycling (15' z2-90s z1-15' z2-180s z1-15' z2-90s z1-15' z2) ; Relax"
        xt = "XT (90s z3>z4)"
        data = {"plan": self.plan.pk, "core_text": "1000m z2", "alt_text": cycling + " // " + xt}
        self.assertEqual(self.client.post(self.url(), data).status_code, 200)
        slot = TrainingSlot.objects.get(plan=self.plan, date=self.day, slot_index=1)
        self.assertEqual(slot.segments.get(type="CORE").text, "1000m z2")
        first, second = slot.segments.filter(type="ALT").order_by("order")
        self.assertEqual((first.text, second.text), (cycling, xt))
        self.assertEqual((first.duration_s, second.duration_s), (3960, 90))
        self.assertEqual(segment_zone_durations(second, lambda _: 0), [("3", 45), ("4", 45)])

    def test_standard_main_notation_saves_both_segments_with_distances(self):
        main = "3*(2*400m z2 p1) sp 3 // 3*(400m z2-300m z3-200m z4-100m z6 p1) sp 3"
        self.assertEqual(self.client.post(self.url(), {"plan": self.plan.pk, "core_text": main}).status_code, 200)
        slot = TrainingSlot.objects.get(plan=self.plan, date=self.day, slot_index=1)
        self.assertEqual(list(slot.segments.filter(type="CORE").order_by("order").values_list("text", "reps", "distance_m")),
                         [(main.split(" // ")[0], 6, 400), (main.split(" // ")[1], 3, 1000)])

    def test_standard_main_progressions_save_as_entered(self):
        main = "Hills - 4*850m z3>z4 p5 // 8*200m t3>t15 p90"
        self.assertEqual(self.client.post(self.url(), {"plan": self.plan.pk, "core_text": main}).status_code, 200)
        slot = TrainingSlot.objects.get(plan=self.plan, date=self.day, slot_index=1)
        segments = slot.segments.filter(type="CORE").order_by("order")
        self.assertEqual(list(segments.values_list("text", "parse_ok")), [(part, True) for part in main.split(" // ")])

    def test_custom_order_persists_across_all_form_sources_am_pm_and_keeps_main_parts(self):
        for source in ['', 'athlete_year','flex']:
            for index in (1,2):
                data={**self.data,'segment_order':','.join(self.custom)}
                if source:data.update(source=source,athlete=self.athlete.id)
                result=self.client.post(self.url(index),data)
                self.assertEqual(result.status_code,200)
                slot=TrainingSlot.objects.filter(date=self.day,slot_index=index).order_by('-updated_at','-id').first()
                slot.refresh_from_db()
                self.assertEqual(slot.segment_order,self.custom)
                expected=['CORE2','WU','CORE','CORE','MOB','CD','SPR','ALT']
                self.assertEqual([s.type for s in slot.segments.all()],expected)
                self.assertEqual([s.type for s in slot.display_segments],expected)
                self.assertEqual([s.text for s in slot.segments.filter(type='CORE')],['2*1000m z2','3*200m z3'])
                params={'plan':slot.plan_id}
                if source:params.update(source=source,athlete=self.athlete.id)
                reopened=self.client.get(self.url(index),params)
                self.assertEqual(reopened.context['segment_order_value'],','.join(self.custom))

    def test_individual_plans_and_editable_coach_diary_enable_controls(self):
        page = self.client.get('/flex-planner/', {'athletes': self.athlete.pk, 'start': self.day.isoformat()})
        self.assertContains(page, 'window.milaInitSegmentOrder(el);', count=2)
        individual = self.client.get(self.url(), {'source': 'flex', 'athlete': self.athlete.pk})
        self.assertContains(individual, 'data-order-move="up"')
        diary = self.client.get(self.url(), {'source': 'athlete_year', 'athlete': self.athlete.pk})
        self.assertContains(diary, "data-ayc-segment-reordering")
        self.assertFalse(self.athlete.diary_segment_reordering_enabled)

    def test_athlete_can_reorder_existing_diary_training_only_when_enabled(self):
        params = {"source": "athlete_year", "athlete": self.athlete.pk}
        self.assertEqual(self.client.post(self.url(), {**self.data, **params}).status_code, 200)
        slot = TrainingSlot.objects.get(athlete=self.athlete, date=self.day, slot_index=1)
        athlete_user = get_user_model().objects.create_user(username="order.athlete")
        self.client.force_login(athlete_user)
        self.assertNotContains(self.client.get("/athlete/settings/"), "Reorder training segments in Diary")
        self.assertNotContains(self.client.get(self.url(), params), "data-ayc-segment-reordering")
        payload = {**self.data, **params, "plan": slot.plan_id, "segment_order": ",".join(self.custom)}
        diary_payload = {**payload, "date": self.day.isoformat(), "slot_index": 1, "slot_text": ""}
        self.assertEqual(self.client.post(self.url(), payload).status_code, 200)
        self.assertEqual(self.client.post("/athlete/year/", diary_payload).status_code, 200)
        slot.refresh_from_db()
        self.assertEqual(slot.segment_order, DEFAULT_SEGMENT_ORDER)

        self.athlete.diary_segment_reordering_enabled = True
        self.athlete.save(update_fields=["diary_segment_reordering_enabled"])
        self.assertContains(self.client.get(self.url(), params), "data-ayc-segment-reordering")
        self.assertEqual(self.client.post("/athlete/year/", diary_payload).status_code, 200)
        slot.refresh_from_db()
        self.assertEqual(slot.segment_order, self.custom)
        self.assertEqual(self.client.get(self.url(), params).context["segment_order_value"], ",".join(self.custom))

    def test_ayc_direct_save_and_virtual_clone_keep_custom_order(self):
        from core.views.calendar import _clone_slot_for_display
        data={**self.data,'athlete':self.athlete.id,'date':self.day.isoformat(),'slot_index':2,'slot_text':'','segment_order':','.join(self.custom)}
        response=self.client.post('/athlete/year/',data)
        self.assertIn(response.status_code,[200,204])
        slot=TrainingSlot.objects.get(athlete=self.athlete,date=self.day,slot_index=2)
        self.assertEqual(slot.segment_order,self.custom)
        clone=_clone_slot_for_display(slot)
        self.assertEqual(clone.segment_order,self.custom)
        self.assertEqual([s.type for s in clone.display_segments],[s.type for s in slot.display_segments])
        html=render_to_string('core/partials/ayc_slot_segments.html',{'cell':{'slot':clone,'day':self.day,'slot_index':2}})
        self.assertLess(html.index('Squats 3x10'),html.index('1000m z1'))

    def test_invalid_order_is_rejected_without_removing_existing_training(self):
        self.client.post(self.url(),self.data)
        before=list(TrainingSegment.objects.values_list('id','text','order'))
        response=self.client.post(self.url(),{**self.data,'segment_order':'CORE,CORE'})
        self.assertEqual(response.status_code,400)
        self.assertEqual(list(TrainingSegment.objects.values_list('id','text','order')),before)
        for value in ['unknown', ['CORE']*7, {'CORE':1}]:
            with self.assertRaises(ValueError):normalize_segment_order(value)

    def test_saved_standard_retains_order_in_load_and_serialization(self):
        from core.models import SavedTrainingTemplate
        data={**self.data,'action':'save_template','template_name':'Custom order','segment_order':','.join(self.custom)}
        response=self.client.post(self.url(),data)
        self.assertEqual(response.status_code,200)
        template=SavedTrainingTemplate.objects.get(name='Custom order')
        self.assertIn('ORDER='+','.join(self.custom),template.text)
        loaded=self.client.post(self.url(),{'plan':self.plan.id,'action':'load_template','template_id':template.id})
        self.assertEqual(loaded.context['segment_order_value'],','.join(self.custom))

    def test_day_copy_paste_retains_order(self):
        self.client.post(self.url(),{**self.data,'segment_order':','.join(self.custom)})
        path=f'/slot-copy/{self.day.year}/{self.day.month}/{self.day.day}/1/?plan={self.plan.id}'
        self.assertEqual(self.client.post(path).status_code,200)
        target=self.day+timedelta(days=1)
        pasted=self.client.post(f'/slot-paste/{target.year}/{target.month}/{target.day}/1/?plan={self.plan.id}')
        self.assertEqual(pasted.status_code,200)
        self.assertEqual(TrainingSlot.objects.get(plan=self.plan,date=target,slot_index=1).segment_order,self.custom)

    def test_reordering_watch_training_keeps_main_measurements_and_strength(self):
        slot=TrainingSlot.objects.create(plan=self.plan,athlete=self.athlete,date=self.day,slot_index=1,source='watch_d',
                  watch_loads=[{'segment':'CORE','meters':1000,'seconds':240,'zone':'2'}])
        slot.segments.create(type='CORE',text='1000m z2',order=1)
        slot.segments.create(type='CORE2',text='Squats',order=2)
        result=self.client.post('/athlete/year/',{'athlete':self.athlete.id,'plan':self.plan.id,'date':self.day.isoformat(),
              'slot_index':1,'slot_text':'','core_text':'1000m z2','core2_text':'Squats','segment_order':','.join(self.custom)})
        self.assertIn(result.status_code,[200,204])
        slot.refresh_from_db()
        self.assertEqual(slot.source,'watch_d')
        self.assertEqual(slot.watch_loads,[{'segment':'CORE','meters':1000,'seconds':240,'zone':'2'}])
        self.assertEqual(slot.segment_order,self.custom)

    def test_view_only_coach_cannot_change_order(self):
        slot=TrainingSlot.objects.create(plan=self.plan,date=self.day,slot_index=1)
        slot.segments.create(type='CORE',text='1000m z2')
        viewer=get_user_model().objects.create_user(username='order-viewer',is_staff=True)
        CoachAccess.objects.create(owner=self.coach,grantee=viewer,can_edit=False)
        self.client.force_login(viewer)
        session=self.client.session
        session['active_coach_owner_id']=self.coach.id
        session.save()
        response=self.client.post(self.url(),{**self.data,'segment_order':','.join(self.custom)})
        self.assertEqual(response.status_code,403)
        slot.refresh_from_db()
        self.assertEqual(slot.segment_order,[])

    def test_view_only_coach_can_save_own_mobile_layout(self):
        from core.models import CoachSettings

        viewer = get_user_model().objects.create_user(username="layout-viewer", is_staff=True)
        CoachAccess.objects.create(owner=self.coach, grantee=viewer, can_edit=False)
        self.client.force_login(viewer)
        session = self.client.session
        session["active_coach_owner_id"] = self.coach.id
        session.save()
        response = self.client.post("/settings/", {
            "action": "save_mobile_layout", "individual_plans_mobile_layout": "day_cards",
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(CoachSettings.objects.get(user=viewer).individual_plans_day_cards)
        self.assertFalse(CoachSettings.objects.filter(user=self.coach, individual_plans_day_cards=True).exists())
        self.assertContains(self.client.get("/settings/"), 'value="day_cards" checked')

    def test_week_copy_paste_retains_order_in_trainer_planner(self):
        self.client.post(self.url(),{**self.data,'segment_order':','.join(self.custom)})
        source=f'/week-copy/{self.day.year}/{self.day.month}/{self.day.day}/?plan={self.plan.id}'
        self.assertEqual(self.client.post(source).status_code,200)
        target=self.day+timedelta(days=7)
        destination=f'/week-paste/{target.year}/{target.month}/{target.day}/?plan={self.plan.id}'
        self.assertEqual(self.client.post(destination).status_code,200)
        self.assertEqual(TrainingSlot.objects.get(plan=self.plan,date=target,slot_index=1).segment_order,self.custom)

    def test_flex_week_copy_paste_keeps_order_and_rejects_invalid_metadata(self):
        import json
        payload={'days':[{'1':{'segment_order':self.custom,'segments':[{'type':'CORE','text':'1000m z2','zone':'2','distance_m':1000,'order':0}]}}]}
        params=f'?athlete={self.athlete.id}&source=flex'
        copied=self.client.post('/flex-week-copy/'+params,{'payload':json.dumps(payload),'source_week_start':self.day.isoformat()})
        self.assertEqual(copied.status_code,200)
        target=self.day+timedelta(days=7)
        pasted=self.client.post('/flex-week-paste/'+params,{'target_week_start':target.isoformat()})
        self.assertEqual(pasted.status_code,200)
        self.assertEqual(TrainingSlot.objects.get(athlete=self.athlete,date=target,slot_index=1).segment_order,self.custom)
        payload['days'][0]['1']['segment_order']=['CORE']
        self.assertEqual(self.client.post('/flex-week-copy/'+params,{'payload':json.dumps(payload)}).status_code,400)
