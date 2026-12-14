from unittest.mock import MagicMock, patch

import pytest

from app.marketplace.schemas import OutcomePackAssetConfig
from app.marketplace.service import MarketplaceError, _install_outcome_pack


def _play(key: str, index: int) -> dict:
    return {
        "key": key,
        "name": key.replace("-", " ").title(),
        "description": "A measurable Marketplace 3.0 Play.",
        "trigger": {"type": "manual"},
        "workflow_steps": [
            {
                "id": f"step-{index}",
                "name": "Review",
                "type": "agent",
                "metadata": {"task": "Review evidence and recommend next action."},
            }
        ],
        "outcome_events": [f"{key.replace('-', '_')}_completed"],
        "kpi_keys": ["automation_rate"],
        "verification": {"mode": "source_of_record"},
    }


def _config() -> OutcomePackAssetConfig:
    keys = [
        "client-risk-radar",
        "revenue-leak-hunter",
        "process-drift-detector",
        "knowledge-gap-miner",
        "executive-morning-command-brief",
        "autonomous-exception-manager",
    ]
    return OutcomePackAssetConfig.model_validate(
        {
            "marketplace_version": "3.0",
            "outcome_contract": {
                "problem": "Cross-functional work is fragmented.",
                "target_outcome": "Coordinate measurable work through verified Plays.",
                "success_criteria": ["All required Plays install and emit measurable outcomes."],
                "outcome_events": ["outcome_pack_value_realized"],
                "kpis": [
                    {
                        "key": "automation_rate",
                        "label": "Automation rate",
                        "unit": "percent",
                        "direction": "increase",
                        "source": "play_runs",
                    }
                ],
            },
            "agents": [
                {
                    "seed_label": "agent:ops",
                    "name": "Operations Agent",
                    "purpose": "Coordinate outcome work.",
                }
            ],
            "plays": [_play(key, index) for index, key in enumerate(keys)],
            "knowledge": [{"seed_label": "sop", "title": "Operating SOP"}],
            "dataset": {
                "entities": [
                    {
                        "name": "work_items",
                        "source": "canonical_workflow_runtime",
                        "fields": ["id", "status"],
                    }
                ],
                "metrics": [
                    {
                        "key": "automation_rate",
                        "label": "Automation rate",
                        "formula": "automated / completed",
                        "unit": "percent",
                    }
                ],
            },
            "dashboard": {
                "title": "Outcome Dashboard",
                "metrics": [
                    {
                        "kpi_key": "automation_rate",
                        "label": "Automation rate",
                        "visualization": "trend",
                    }
                ],
            },
            "skills": ["operational-analysis"],
        }
    )


def test_outcome_pack_composes_existing_gravitre_primitives() -> None:
    config = _config()
    client = MagicMock()
    with patch(
        "app.marketplace.service._install_ai_agent",
        return_value={"entityType": "operator", "entityId": "agent-1"},
    ), patch(
        "app.marketplace.service._install_knowledge_pack",
        return_value={"entityType": "knowledge_pack", "entityId": "rag-1", "ragSourceIds": ["rag-1"]},
    ), patch(
        "app.marketplace.service._install_dataset_pack",
        return_value={"entityType": "dataset_pack", "entityId": "dataset-1", "datasetPackId": "dataset-1"},
    ), patch(
        "app.marketplace.service._install_dashboard_pack",
        return_value={"entityType": "dashboard_pack", "entityId": "dashboard-1", "dashboardPackId": "dashboard-1"},
    ), patch(
        "app.marketplace.service._install_play_asset",
        side_effect=[
            {
                "playKey": play.key,
                "playVersion": "1",
                "playInstallationId": f"play-inst-{index}",
                "workflowId": f"workflow-{index}",
                "operatingMode": "OBSERVE",
            }
            for index, play in enumerate(config.plays)
        ],
    ) as play_install:
        result = _install_outcome_pack(
            client,
            "org-1",
            {"id": "11111111-1111-1111-1111-111111111111", "slug": "test-outcome-pack"},
            config,
            actor_id="user-1",
            environment_name="production",
            connector_ids={},
        )

    assert result["entityType"] == "outcome_pack"
    assert result["marketplaceVersion"] == "3.0"
    assert result["executionAuthority"] == "canonical_workflow_runtime"
    assert result["datasetPackId"] == "dataset-1"
    assert result["dashboardPackId"] == "dashboard-1"
    assert len(result["plays"]) == 6
    assert len(result["workflowIds"]) == 6
    assert play_install.call_count == 6


def test_outcome_pack_fails_closed_when_required_play_cannot_install() -> None:
    config = _config()
    client = MagicMock()
    with patch(
        "app.marketplace.service._install_ai_agent",
        return_value={"entityType": "operator", "entityId": "agent-1"},
    ), patch(
        "app.marketplace.service._install_knowledge_pack",
        return_value={"entityType": "knowledge_pack", "entityId": "rag-1", "ragSourceIds": ["rag-1"]},
    ), patch(
        "app.marketplace.service._install_dataset_pack",
        return_value={"entityType": "dataset_pack", "entityId": "dataset-1", "datasetPackId": "dataset-1"},
    ), patch(
        "app.marketplace.service._install_dashboard_pack",
        return_value={"entityType": "dashboard_pack", "entityId": "dashboard-1", "dashboardPackId": "dashboard-1"},
    ), patch(
        "app.marketplace.service._install_play_asset",
        side_effect=RuntimeError("play could not bind"),
    ):
        with pytest.raises(MarketplaceError) as exc:
            _install_outcome_pack(
                client,
                "org-1",
                {"id": "11111111-1111-1111-1111-111111111111", "slug": "test-outcome-pack"},
                config,
                actor_id="user-1",
                environment_name="production",
                connector_ids={},
            )

    assert exc.value.code == "OUTCOME_PACK_COMPONENT_FAILED"
    assert exc.value.details["failures"]


def _install_one_pack_play(version_side_effect=None):
    from app.marketplace.service import _install_play_asset
    from tests.marketplace.conftest import marketplace_table_mock

    play_cfg = _config().plays[0]
    client = MagicMock()
    client.table.side_effect = lambda _name: marketplace_table_mock()
    with patch("app.marketplace.service.ensure_active_workflow_version", return_value="v-1",
               side_effect=version_side_effect) as version, \
         patch("app.plays.workflow_bindings.bind_play_to_workflow", return_value={"workflowId": "wf-1"}), \
         patch("app.marketplace.service._ensure_agents_for_workflow_steps", return_value={}):
        _install_play_asset(client, "org-1",
                            {"id": "11111111-1111-1111-1111-111111111111", "slug": "pack", "asset_type": "outcome_pack",
                             "config": _config().model_dump(mode="json")},
                            play_cfg, actor_id="user-1", environment_name="production", connector_ids={}, agent_ids={})
    return version


def test_a_play_installed_through_an_outcome_pack_keeps_its_approval_policy() -> None:
    # Nexus 0e5fef24b item 3: the Play-ness of the workflow, not the parent asset type, decides.
    version = _install_one_pack_play()
    assert version.call_args.kwargs["demo_execute_policy"] is False


def test_a_pack_play_whose_version_cannot_be_created_fails_the_play() -> None:
    with pytest.raises(MarketplaceError) as exc:
        _install_one_pack_play(RuntimeError("db down"))
    assert exc.value.code == "INSTALL_FAILED"
