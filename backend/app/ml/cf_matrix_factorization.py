"""CF matrix factorization — user × item latent factors (advisory soft-rank only).

Uses TruncatedSVD on the org interaction matrix (ALS-style latent factors).
Never auto-executes recommendations.
"""
from __future__ import annotations

import asyncio
import pickle
from collections.abc import Callable
from typing import Any

import numpy as np
from sklearn.decomposition import TruncatedSVD

from app.ml.base import BaseMLModel, ModelMetrics, ModelStatus, ModelType
from app.ml.cf_soft_rank import one_order

MIN_INTERACTIONS = 50
MIN_USERS = 2
MIN_ITEMS = 3
DEFAULT_N_COMPONENTS = 8
ORG_ACTOR_PREFIX = "org:"
FOLDS = 5
MIN_HELD_OUT_PAIRS = 30
MIN_PEOPLE_COMPARED = 6


def _factors(matrix: np.ndarray, components: int) -> tuple[np.ndarray, np.ndarray]:
    """People and items as factors. Negatives are moved up first, for the stability of TruncatedSVD; that moves every score alike."""
    svd = TruncatedSVD(n_components=components, random_state=42)
    people = svd.fit_transform(matrix - min(matrix.min(), 0.0))
    return people, svd.components_.T


def held_out_order(matrix: np.ndarray, scores_from: Callable[[np.ndarray], np.ndarray], *, seed: int = 0) -> tuple[float | None, np.ndarray]:
    """Of two items a person treated differently, how often the one they liked more is scored higher, by scores made without those answers.

    What they did with a fifth of the items is hidden at a time. A hidden item is compared with the other hidden ones and with those they
    never touched. 0.5 is chance. None when there is too little to say. With it, the same for each person, NaN where nothing was hidden.
    """
    known = np.argwhere(matrix != 0)
    np.random.default_rng(seed).shuffle(known)
    right, pairs = np.zeros(len(matrix)), np.zeros(len(matrix))
    for fold in np.array_split(known, FOLDS):
        if not len(fold):
            continue
        hidden = np.zeros(matrix.shape, dtype=bool)
        hidden[tuple(fold.T)] = True
        scores = scores_from(np.where(hidden, 0.0, matrix))
        for person, item in fold:
            others = (hidden[person] | (matrix[person] == 0)) & (matrix[person] != matrix[person, item])
            ahead = (scores[person, item] - scores[person, others]) * np.sign(matrix[person, item] - matrix[person, others])
            right[person] += np.sum(ahead > 1e-9) + 0.5 * np.sum(np.abs(ahead) <= 1e-9)
            pairs[person] += others.sum()
    each = np.divide(right, pairs, out=np.full(len(matrix), np.nan), where=pairs > 0)
    return (float(right.sum() / pairs.sum()) if pairs.sum() >= MIN_HELD_OUT_PAIRS else None), each


def clearly_better(each: np.ndarray, than: np.ndarray | float) -> bool:
    """Better for people in general: the average gain is more than three times what it could be off by. It's asked every two weeks, so twice would let
    chance through within a year."""
    gain = each - than
    gain = gain[~np.isnan(gain)]
    return len(gain) >= MIN_PEOPLE_COMPARED and float(gain.mean()) > 3 * float(gain.std(ddof=1)) / len(gain) ** 0.5 + 1e-9


class CfMatrixFactorizer(BaseMLModel):
    """Latent-factor recommender for heuristic card soft-rank."""

    model_type = ModelType.EMBEDDING
    catalog_status = ModelStatus.TRAINED
    advisory_only = True
    MIN_TRAINING_EXAMPLES = MIN_INTERACTIONS

    def __init__(self) -> None:
        self._user_index: dict[str, int] = {}
        self._item_index: dict[str, int] = {}
        self._user_ids: list[str] = []
        self._item_ids: list[str] = []
        self._user_factors: np.ndarray | None = None
        self._item_factors: np.ndarray | None = None
        self._item_bias: np.ndarray | None = None
        self._global_mean: float = 0.0
        self._n_components: int = DEFAULT_N_COMPONENTS
        self._trained: bool = False

    @property
    def is_trained(self) -> bool:
        return bool(self._trained and self._item_factors is not None)

    def build_matrix(
        self,
        interactions: list[dict[str, Any]],
    ) -> tuple[np.ndarray, list[str], list[str]]:
        """Aggregate interactions into dense user×item rating matrix."""
        users: dict[str, int] = {}
        items: dict[str, int] = {}
        triples: list[tuple[str, str, float]] = []
        for row in interactions:
            actor = str(row.get("actor_id") or row.get("user_id") or "").strip()
            item = str(row.get("item_key") or "").strip()
            if not actor or not item:
                continue
            weight = float(row.get("weight") or 0.0)
            if actor not in users:
                users[actor] = len(users)
            if item not in items:
                items[item] = len(items)
            triples.append((actor, item, weight))

        user_ids = [""] * len(users)
        for uid, idx in users.items():
            user_ids[idx] = uid
        item_ids = [""] * len(items)
        for iid, idx in items.items():
            item_ids[idx] = iid

        matrix = np.zeros((len(user_ids), len(item_ids)), dtype=np.float64)
        for actor, item, weight in triples:
            matrix[users[actor], items[item]] += weight
        return matrix, user_ids, item_ids

    async def train(
        self,
        X: np.ndarray | list[dict] | None = None,
        y: Any = None,
        *,
        interactions: list[dict[str, Any]] | None = None,
        n_components: int = DEFAULT_N_COMPONENTS,
        **kwargs: Any,
    ) -> ModelMetrics:
        _ = y, kwargs
        return await asyncio.to_thread(self._fit, X, interactions, n_components)

    def _fit(self, X: Any, interactions: list[dict[str, Any]] | None, n_components: int) -> ModelMetrics:
        rows = interactions or (list(X) if isinstance(X, list) else [])
        if len(rows) < MIN_INTERACTIONS:
            raise ValueError(f"Need at least {MIN_INTERACTIONS} interactions, got {len(rows)}")

        matrix, user_ids, item_ids = self.build_matrix(rows)
        if len(user_ids) < MIN_USERS:
            raise ValueError(f"Need at least {MIN_USERS} actors, got {len(user_ids)}")
        if len(item_ids) < MIN_ITEMS:
            raise ValueError(f"Need at least {MIN_ITEMS} items, got {len(item_ids)}")

        # sklearn requires n_components < n_samples and <= n_features.
        most = int(max(1, min(len(user_ids) - 1, len(item_ids), n_components)))

        def made_with(components: int) -> Callable[[np.ndarray], np.ndarray]:
            def scores_from(seen: np.ndarray) -> np.ndarray:
                people, items = _factors(seen, components)
                # As the cards are ranked, popularity included, so that what is scored is what people see.
                return one_order(people @ items.T, np.tile(seen.sum(axis=0), (len(seen), 1)))
            return scores_from

        # As many factors as the data allows copies it, gaps included, and says nothing about an item somebody hasn't seen. So the
        # number is chosen on hidden answers, and the score comes from hiding others.
        tried = {n: held_out_order(matrix, made_with(n))[0] for n in range(1, most + 1)}
        n_comp = max(tried, key=lambda n: (tried[n] or 0.0, -n))
        order, each = held_out_order(matrix, made_with(n_comp), seed=1)
        popular, by_popularity = held_out_order(matrix, lambda seen: np.tile(seen.mean(axis=0), (len(seen), 1)), seed=1)
        user_factors, item_factors = _factors(matrix, n_comp)
        residual = matrix - (user_factors @ item_factors.T + min(matrix.min(), 0.0))

        self._user_ids = user_ids
        self._item_ids = item_ids
        self._user_index = {u: i for i, u in enumerate(user_ids)}
        self._item_index = {it: i for i, it in enumerate(item_ids)}
        self._user_factors = user_factors.astype(np.float64)
        self._item_factors = item_factors.astype(np.float64)
        # How popular an item is has its own place in the ranking (cf_soft_rank); added here too, it drowned what a person likes.
        self._item_bias = np.zeros(len(item_ids), dtype=np.float64)
        self._global_mean = 0.0
        self._n_components = n_comp
        self._trained = True

        return ModelMetrics(
            auc_roc=order,  # No error on what it was made from: a release compares these, and that error only says how well it copies.
            training_samples=len(rows),
            validation_samples=int(np.count_nonzero(matrix)),
            custom_metrics={
                "n_users": len(user_ids),
                "n_items": len(item_ids),
                "n_components": n_comp,
                "feature_basis": "hidden_interactions",
                "popularity_auc": popular,
                # Without a model, popularity is what ranks.
                "better_than_popular": order is not None and clearly_better(each, 0.5) and clearly_better(each, by_popularity),
                "training_rmse": float(np.sqrt(np.mean(np.square(residual)))),
                "method": "truncated_svd",
                "advisory_only": True,
            },
        )

    def score_items(
        self,
        *,
        actor_id: str | None = None,
        org_id: str | None = None,
        item_keys: list[str] | None = None,
    ) -> dict[str, float]:
        """Score item keys for an actor (falls back to org mean user factors)."""
        if not self.is_trained or self._user_factors is None or self._item_factors is None:
            return {}

        user_vec = self._resolve_user_vector(actor_id=actor_id, org_id=org_id)
        if user_vec is None:
            return {}

        keys = item_keys or list(self._item_ids)
        scores: dict[str, float] = {}
        for key in keys:
            idx = self._item_index.get(key)
            if idx is None:
                continue
            item_vec = self._item_factors[idx]
            bias = float(self._item_bias[idx]) if self._item_bias is not None else 0.0
            scores[key] = float(np.dot(user_vec, item_vec) + bias + self._global_mean)
        return scores

    def _resolve_user_vector(
        self,
        *,
        actor_id: str | None,
        org_id: str | None,
    ) -> np.ndarray | None:
        assert self._user_factors is not None
        if actor_id and actor_id in self._user_index:
            return self._user_factors[self._user_index[actor_id]]
        if org_id:
            org_actor = f"{ORG_ACTOR_PREFIX}{org_id}"
            if org_actor in self._user_index:
                return self._user_factors[self._user_index[org_actor]]
        # Mean user latent vector (org-level collaborative prior).
        return self._user_factors.mean(axis=0)

    async def predict(
        self,
        X: np.ndarray | list[dict],
        return_probabilities: bool = False,
        **kwargs: Any,
    ) -> tuple[list[Any], list[dict[str, float]] | None]:
        _ = return_probabilities
        actor_id = kwargs.get("actor_id")
        org_id = kwargs.get("org_id")
        item_keys = None
        if isinstance(X, list) and X and isinstance(X[0], dict):
            item_keys = [str(r.get("item_key") or r.get("id") or "") for r in X]
        scores = self.score_items(actor_id=actor_id, org_id=org_id, item_keys=item_keys)
        ordered = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        return [{"item_key": k, "score": v} for k, v in ordered], None

    def save(self) -> bytes:
        return pickle.dumps(
            {
                "user_ids": self._user_ids,
                "item_ids": self._item_ids,
                "user_factors": self._user_factors,
                "item_factors": self._item_factors,
                "item_bias": self._item_bias,
                "global_mean": self._global_mean,
                "n_components": self._n_components,
                "trained": self._trained,
            }
        )

    def load(self, data: bytes) -> None:
        payload = pickle.loads(data)
        self._user_ids = list(payload.get("user_ids") or [])
        self._item_ids = list(payload.get("item_ids") or [])
        self._user_index = {u: i for i, u in enumerate(self._user_ids)}
        self._item_index = {it: i for i, it in enumerate(self._item_ids)}
        self._user_factors = payload.get("user_factors")
        self._item_factors = payload.get("item_factors")
        self._item_bias = payload.get("item_bias")
        self._global_mean = float(payload.get("global_mean") or 0.0)
        self._n_components = int(payload.get("n_components") or DEFAULT_N_COMPONENTS)
        self._trained = bool(payload.get("trained"))
