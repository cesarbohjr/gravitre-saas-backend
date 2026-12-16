from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch

import pytest

from app.outcome_packs.memory_store import MemoryStore
from app.services.operational_resource_forecast import (adaptive_order, duration_estimates, scheduled_fires,
    operational_resource_plan, scheduler_priorities, _pool_projection)
from app.services import workflow_schedule_service as scheduler
from app.services.predictive_operations_engine import PredictiveOperationsEngine

NOW=datetime(2026,5,29,8,5,tzinfo=timezone.utc)


def run(i,**kw):
    start=NOW-timedelta(days=1,hours=i)
    return {"id":str(i),"org_id":"org","environment":"production","workflow_id":"wf", "trigger_type":"schedule",
        "run_type":"execute","status":"completed","created_at":start.isoformat(),"completed_at":(start+timedelta(seconds=120)).isoformat(),**kw}


def schedule(id="s", **kw):
    return {"id":id,"org_id":"org","environment":"production","workflow_id":"wf","enabled":True,
            "cron_expression":"0 * * * *","next_run_at":NOW.replace(minute=0).isoformat(),**kw}


class Store(MemoryStore):
    def table(self,name):
        q=super().table(name); execute=q.execute
        # SQL equality for boolean values; emulate PostgREST exact head count.
        old_eq=q.eq
        def eq(key,value):
            if isinstance(value,bool):
                q.filters.append(lambda r:r.get(key) is value)
                return q
            return old_eq(key,value)
        q.eq=eq
        old_select=q.select
        def select(*a,**kw):
            if kw.get('count')=='exact':
                q.execute=lambda:SimpleNamespace(count=len(execute().data))
            return old_select(*a,**kw)
        q.select=select
        return q


def db():
    store=Store()
    store.tables['organizations']=[{'id':'org','settings':{'enterprise':{'workflowScheduling':{'maxActiveScheduledRuns':1,'adaptiveOrdering':True,'schedulePriorities':{'s':3}}, 'autonomousResourcePool':{'maxActionsPerDay':10}}}}]
    store.tables['workflow_runs']=[run(i) for i in range(5)]+[run(50,environment='sandbox',status='running')]
    store.tables['workflow_schedules']=[schedule()]
    return store


def test_measured_duration_requires_distinct_valid_recent_scoped_runs():
    rows=[run(i) for i in range(4)]
    rows.extend([run(1),run(5,org_id='other'),run(6,environment='sandbox'),run(7,status='failed'),run(8,completed_at=NOW.isoformat(),created_at=(NOW+timedelta(days=1)).isoformat())])
    assert duration_estimates(rows,org_id='org',environment='production',now=NOW)['wf']=={'sample_count':4,'median_seconds':None,'p90_seconds':None}
    rows.append(run(9))
    assert duration_estimates(rows,org_id='org',environment='production',now=NOW)['wf']=={'sample_count':5,'median_seconds':120,'p90_seconds':120}


def test_demand_counts_one_overdue_window_not_all_missed_fires():
    row=schedule(next_run_at=(NOW-timedelta(days=2)).replace(minute=0).isoformat())
    assert scheduled_fires(row,NOW,NOW+timedelta(hours=24))==25
    assert scheduled_fires(schedule(schedule_type='once'),NOW,NOW+timedelta(hours=24))==1
    assert scheduled_fires(schedule(enabled=False),NOW,NOW+timedelta(hours=24))==0
    assert scheduled_fires(schedule(next_run_at=None),NOW,NOW+timedelta(hours=24)) is None
    assert scheduled_fires(schedule(cron_expression="* * * * *"),NOW,NOW+timedelta(hours=24)) is None


def test_plan_distinguishes_environment_demand_from_org_active_capacity():
    result=operational_resource_plan(db(),'org','production',now=NOW)
    assert result['advisory_only'] and result['nominal_fires']==25
    assert result['estimated_slot_hours']==.833
    assert result['capacity']['active_scheduled_runs']==1 # sandbox counts against shared cap
    assert result['capacity']['remaining_active_slots']==0
    assert result['capacity']['review_pressure'] is True
    assert result['recommendations'][0]['type']=='active_capacity_saturated'
    assert result['resource_pool']['status']=='insufficient_history'
    assert result['resource_pool']['dimensions']['action_count']['allocated_today'] is None


def test_unknown_duration_does_not_become_zero_total():
    store=db();store.tables['workflow_schedules'].append(schedule('unknown',workflow_id='other'))
    result=operational_resource_plan(store,'org','production',now=NOW)
    assert result['status']=='partial' and result['estimated_slot_hours'] is None
    assert result['demand'][1]['estimated_slot_hours'] is None


def test_pool_needs_complete_history_and_scope():
    store=db();store.tables['organization_autonomous_usage_daily']=[{'org_id':'org','usage_date':(NOW.date()-timedelta(days=i)).isoformat(), 'action_count':i+7,'token_count':5,'spend_usd':1.0} for i in range(8)]
    plan=operational_resource_plan(store,'org','production',now=NOW)['resource_pool']
    assert plan['status']=='estimated' and plan['dimensions']['action_count']['historical_p90']==14
    assert plan['dimensions']['action_count']['review_pressure'] is True
    assert plan['dimensions']['action_count']['remaining_today']==3
    store.tables['organization_autonomous_usage_daily'].pop()
    assert operational_resource_plan(store,'org','production',now=NOW)['resource_pool']['dimensions']['action_count']['typical_day_estimate'] is None


def test_priority_order_is_bounded_by_age_and_missing_history_fifo():
    older=schedule('old',next_run_at=(NOW-timedelta(hours=3)).isoformat())
    short=schedule('short',workflow_id='fast')
    high=schedule('high',workflow_id='slow')
    other=schedule('other',workflow_id='slow',next_run_at=(NOW-timedelta(minutes=10)).isoformat())
    estimates={('production','fast'):{'p90_seconds':5},('production','slow'):{'p90_seconds':60},('production','wf'):{'p90_seconds':100}}
    rows=[short,high,older,other]
    assert [x['id'] for x in adaptive_order(rows,{'high':3},estimates,NOW)]==['old','high','short','other']
    assert [x['id'] for x in adaptive_order(rows,{'high':3},{},NOW)]==['old','high','other','short']


def test_real_scheduler_preserves_tenant_interleave_and_falls_back_on_missing_policy():
    store=db(); rows=[schedule('low'),schedule('s'),schedule('b',org_id='other')]
    assert [r['id'] for r in scheduler._fair_order(rows,client=store,now=NOW)]==['b','s','low']
    store.tables['organizations'][0]['settings']={}
    assert [r['id'] for r in scheduler._fair_order(rows,client=store,now=NOW)]==['b','low','s']


@pytest.mark.asyncio
async def test_admin_resource_plan_engine_is_read_only_and_scope_bound():
    engine=PredictiveOperationsEngine()
    with patch('app.workflows.repository.get_supabase_client',return_value=db()):
        result=await engine.operational_resource_plan('org','production')
    assert result['environment']=='production' and result['advisory_only']


@pytest.mark.asyncio
async def test_confidence_does_not_become_risk():
    from app.ml.base import ModelStatus
    model=AsyncMock();model.predict_structured.return_value={'status':'ok','confidence':.95}
    with patch('app.services.predictive_operations_engine.get_org_model_status',AsyncMock(return_value={'catalog_status':ModelStatus.TRAINED.value})),patch('app.ml.model_catalog.load_org_trained_catalog_model',AsyncMock(return_value=model)):
        result=await PredictiveOperationsEngine()._predict_model('org','revenue_forecaster')
    assert result['risk_score'] is None


def test_predictive_signal_risk_is_not_confidence():
    from app.services.business_signals_engine import BusinessSignalsEngine
    sig=BusinessSignalsEngine._normalize_signal({'title':'risk','risk_score':.9},source='predictive_operations',signal_type='risk')
    assert sig['risk_score']==.9 and sig['confidence'] is None


@pytest.mark.asyncio
async def test_admin_endpoint_binds_authenticated_org_and_environment(async_client):
    from app.auth.dependencies import require_admin,get_environment_context
    from app.main import app
    from app.config import get_settings
    engine=AsyncMock();engine.operational_resource_plan.return_value={'status':'estimated','advisory_only':True}
    saved=dict(app.dependency_overrides)
    try:
        app.dependency_overrides[require_admin]=lambda:({'user_id':'authorized'},'tenant-bound')
        app.dependency_overrides[get_environment_context]=lambda:'sandbox'
        with patch('app.services.predictive_operations_engine.get_predictive_operations_engine',return_value=engine):
            response=await async_client.get('/api/admin/intelligence/predictive-ops/resource-plan?org_id=other')
        assert response.status_code==200
        engine.operational_resource_plan.assert_awaited_once_with('tenant-bound','sandbox')
    finally:
        app.dependency_overrides.clear();app.dependency_overrides.update(saved)
