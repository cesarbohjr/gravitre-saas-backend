from datetime import datetime,timedelta,timezone
import pickle
from unittest.mock import AsyncMock,MagicMock,patch

import pytest

from app.ml.capacity_series import daily_capacity_series
from app.ml.predictive_ops_models import CapacityForecaster
from app.ml.intelligence_training import train_capacity_forecaster

TODAY=datetime.now(timezone.utc).date()


def row(i,value=15,**kw):
    return {'org_id':'org','target_entity_type':'organization','target_entity_id':'org','metric_name':'ticket_volume',
        'metric_value_after':value,'measured_at':f'{TODAY-timedelta(days=i)}T23:59:00+00:00',**kw}


def test_multiple_same_day_rows_cannot_meet_daily_gate_and_conflicts_break_series():
    assert len(daily_capacity_series([row(1)]*100,'org'))==1
    rows=[row(i) for i in range(1,22)]
    assert len(daily_capacity_series(rows,'org'))==21
    assert len(daily_capacity_series(rows+[row(4,99)],'org'))==3
    assert len(daily_capacity_series([r for r in rows if r!=row(2)]+[row(2,org_id='other'),row(2,True)],'org'))==1


@pytest.mark.asyncio
async def test_temporal_forecast_falling_demand_no_false_risk_or_fake_interval():
    series=daily_capacity_series([row(i,50+i) for i in range(1,22)],'org')
    model=CapacityForecaster();metrics=await model.train([],time_series=series)
    assert metrics.mae==0 and metrics.validation_samples>=3
    result=await model.predict_structured(horizon_days=7)
    assert result['forecast_values']==[50,49,48,47,46,45,44]
    assert result['forecast_dates'][0]==TODAY.isoformat()
    assert 'risk_score' not in result and 'confidence_interval' not in result
    restored=CapacityForecaster(); restored.load(model.save())
    assert await restored.predict_structured(horizon_days=7)==result


@pytest.mark.asyncio
async def test_legacy_undated_and_stale_artifact_rejected():
    model=CapacityForecaster()
    with pytest.raises(ValueError): model.load(pickle.dumps({'series':[1]*21,'fitted':True}))
    with pytest.raises(ValueError): model.load(pickle.dumps({'version':2,'series':[1]*21,'last_day':str(TODAY-timedelta(days=2)),'validation_mae':0}))
    with pytest.raises(ValueError): await model.train([],time_series=[{'value':1}]*21)


@pytest.mark.asyncio
async def test_no_training_permission_no_feature_read():
    db=MagicMock()
    with patch('app.ml.training_consent.training_is_approved',AsyncMock(return_value=False)):
        result=await train_capacity_forecaster('org',client=db)
    assert result['reason']=='training_permission_inactive';db.table.assert_not_called()


@pytest.mark.asyncio
async def test_inactive_capacity_consent_does_not_load_artifact_or_data():
    from app.ml.model_catalog import get_org_model_status
    with patch('app.ml.training_consent.training_is_approved',AsyncMock(return_value=False)), patch('app.ml.model_catalog._count_org_data_points') as counts:
        result=await get_org_model_status('org','capacity_forecaster')
    assert result['runtime_status']=='dormant' and result['artifact_loaded'] is False
    counts.assert_not_called()


@pytest.mark.asyncio
async def test_worse_than_persistence_never_registers_artifact():
    series=daily_capacity_series([row(i,10 if i%2 else 20) for i in range(1,30)],'org')
    # A trend following the preceding monotonically rising history overshoots a plateau.
    for i,item in enumerate(series):
        item['value']=min(i,20)
    # Verify the actual temporal gate against a deliberately poor challenger.
    from app.ml.base import ModelMetrics
    metrics=ModelMetrics(mae=2,custom_metrics={'one_day_naive_mae':1})
    with patch('app.ml.training_consent.training_is_approved',AsyncMock(return_value=True)),patch('app.ml.capacity_series.load_daily_capacity_series',return_value=series),patch.object(CapacityForecaster,'train',AsyncMock(return_value=metrics)),patch('app.ml.intelligence_training.register_trained_artifact_detailed',AsyncMock()) as register:
        result=await train_capacity_forecaster('org',client=MagicMock())
    assert result['reason']=='not_better_than_naive'
    register.assert_not_awaited()


@pytest.mark.asyncio
async def test_consent_revocation_before_publication_aborts_registration():
    series=daily_capacity_series([row(i,10) for i in range(1,22)],'org')
    with patch('app.ml.training_consent.training_is_approved',AsyncMock(side_effect=[True,False])),patch('app.ml.capacity_series.load_daily_capacity_series',return_value=series),patch('app.ml.intelligence_training.register_trained_artifact_detailed',AsyncMock()) as register:
        result=await train_capacity_forecaster('org',client=MagicMock())
    assert result['reason']=='training_permission_inactive'
    register.assert_not_awaited()
