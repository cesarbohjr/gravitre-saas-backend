"""The default ledger follows refreshed settings; never inherit another scope."""
from types import SimpleNamespace

from app.services import strategy_performance_ledger as ranking


def test_implicit_ledger_refreshes_current_settings_and_never_inherits_explicit_scope(monkeypatch):
    inactive = SimpleNamespace(objective_verified_reuse_qualification_enabled=False)
    scoped = SimpleNamespace(objective_verified_reuse_qualification_enabled=True,
        objective_verified_reuse_qualification_org_id="qualification-org",
        objective_verified_reuse_qualification_environment_id="qualification-environment")
    foreign = SimpleNamespace(objective_verified_reuse_qualification_enabled=True,
        objective_verified_reuse_qualification_org_id="different-org",
        objective_verified_reuse_qualification_environment_id="different-environment")
    active = [inactive]
    monkeypatch.setattr(ranking, "_ledger", None)
    monkeypatch.setattr(ranking, "get_settings", lambda: active[0])
    first = ranking.get_strategy_performance_ledger()
    assert first.settings is inactive
    assert ranking.get_strategy_performance_ledger() is first
    active[0] = scoped
    second = ranking.get_strategy_performance_ledger()
    assert second is not first and second.settings is scoped
    assert ranking.get_strategy_performance_ledger() is second
    explicit = ranking.get_strategy_performance_ledger(foreign)
    assert explicit.settings is foreign
    # A default caller must return to the actual process scope.
    restored = ranking.get_strategy_performance_ledger()
    assert restored is not explicit and restored.settings is scoped
    assert ranking.get_strategy_performance_ledger() is restored
    active[0] = inactive
    assert ranking.get_strategy_performance_ledger().settings is inactive
