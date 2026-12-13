"""Append-only, hash-chained registry of experiments with frozen acceptance criteria.

Rules enforced in code (not by convention):
  * criteria, universe, periods, costs and parameters are frozen at PRE-registration (criteria_hash);
  * an experiment can be completed once, and only with the same criteria_hash;
  * the number of variants tested is counted globally and per family; budgets cannot be exceeded;
  * every period already examined is DEVELOPMENT data; it can never be declared an independent holdout;
  * tampering with any past line breaks the hash chain (`verify`).
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

GENESIS = "0" * 64
# Everything up to the programme start was examined by earlier research (DEV/VAL/OOS reuse, LIVE/paper observation).
INITIAL_EXAMINED = [("2017-08-01", "2026-12-13", "ALL history examined by earlier research and by LIVE/paper observation")]


class RegistryError(RuntimeError):
    pass


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def sha(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class ExperimentRegistry:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._append({"type": "GENESIS", "examined_periods": [list(p) for p in INITIAL_EXAMINED]})

    # ------------------------------------------------------------------ storage
    def _lines(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _append(self, body: dict[str, Any]) -> dict[str, Any]:
        lines = self._lines() if self.path.exists() and self.path.stat().st_size else []
        previous = lines[-1]["hash"] if lines else GENESIS
        record = {"seq": len(lines) + 1, "at": datetime.now(timezone.utc).isoformat(), "prev": previous, **body}
        record["hash"] = sha({k: v for k, v in record.items() if k != "hash"})
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(canonical(record) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        return record

    def verify(self) -> bool:
        previous = GENESIS
        for record in self._lines():
            body = {k: v for k, v in record.items() if k != "hash"}
            if record["prev"] != previous or record["hash"] != sha(body):
                raise RegistryError(f"CHAIN_BROKEN_AT_{record['seq']}")
            previous = record["hash"]
        return True

    # ------------------------------------------------------------------ periods
    def examined_periods(self) -> list[tuple[str, str]]:
        spans = [tuple(p[:2]) for r in self._lines() if r["type"] == "GENESIS" for p in r["examined_periods"]]
        spans += [tuple(p[:2]) for r in self._lines() if r["type"] == "COMPLETED" for p in r.get("periods_examined", [])]
        return spans

    def classify_period(self, start: str, end: str) -> str:
        for s, e in self.examined_periods():
            if start <= e and end >= s:
                return "DEVELOPMENT"
        return "UNSEEN"

    def independent_evaluation_allowed(self, start: str, end: str) -> bool:
        return self.classify_period(start, end) == "UNSEEN"

    # ------------------------------------------------------------------ budgets
    def set_budget(self, family: str, max_variants: int, rationale: str) -> None:
        if any(r["type"] == "BUDGET" and r["family"] == family for r in self._lines()):
            raise RegistryError("BUDGET_ALREADY_FROZEN")
        self._append({"type": "BUDGET", "family": family, "max_variants": int(max_variants), "rationale": rationale})

    def budget(self, family: str) -> int | None:
        for record in self._lines():
            if record["type"] == "BUDGET" and record["family"] == family:
                return record["max_variants"]
        return None

    def variants_used(self, family: str | None = None) -> int:
        return sum(r["variants_tested"] for r in self._lines() if r["type"] == "COMPLETED" and (family is None or r["family"] == family))

    def variants_planned_open(self, family: str) -> int:
        completed = {r["experiment_id"] for r in self._lines() if r["type"] == "COMPLETED"}
        return sum(r["variants_planned"] for r in self._lines()
                   if r["type"] == "PREREGISTERED" and r["family"] == family and r["experiment_id"] not in completed)

    # ------------------------------------------------------------------ lifecycle
    def preregister(self, *, family: str, hypothesis: str, rationale: str, strategy: str, params: Mapping[str, Any],
                    universe: Sequence[str], periods: Mapping[str, Sequence[str]], costs: Mapping[str, Any],
                    metrics: Sequence[str], criteria: Mapping[str, Any], variants_planned: int,
                    dataset_ids: Sequence[str], dataset_hashes: Mapping[str, str]) -> str:
        if not hypothesis.strip() or not rationale.strip():
            raise RegistryError("HYPOTHESIS_AND_ECONOMIC_RATIONALE_REQUIRED")
        budget = self.budget(family)
        if budget is not None and self.variants_used(family) + self.variants_planned_open(family) + variants_planned > budget:
            raise RegistryError("FAMILY_VARIANT_BUDGET_EXCEEDED")
        classes = {name: self.classify_period(span[0], span[1]) for name, span in periods.items()}
        experiment_id = f"EXP-{len([r for r in self._lines() if r['type'] == 'PREREGISTERED']) + 1:04d}"
        record = self._append({
            "type": "PREREGISTERED", "experiment_id": experiment_id, "family": family, "hypothesis": hypothesis,
            "rationale": rationale, "strategy": strategy, "params": dict(params), "universe": list(universe),
            "periods": {k: list(v) for k, v in periods.items()}, "period_classification": classes, "costs": dict(costs),
            "metrics": list(metrics), "criteria": dict(criteria), "criteria_hash": sha(dict(criteria)),
            "variants_planned": int(variants_planned), "dataset_ids": list(dataset_ids), "dataset_hashes": dict(dataset_hashes)})
        return record["experiment_id"]

    def get(self, experiment_id: str) -> dict[str, Any]:
        for record in self._lines():
            if record["type"] == "PREREGISTERED" and record["experiment_id"] == experiment_id:
                return record
        raise RegistryError("UNKNOWN_EXPERIMENT")

    def complete(self, experiment_id: str, *, criteria_hash: str, variants_tested: int, results: Mapping[str, Any],
                 decision: str, reason: str) -> dict[str, Any]:
        prereg = self.get(experiment_id)
        if any(r["type"] == "COMPLETED" and r["experiment_id"] == experiment_id for r in self._lines()):
            raise RegistryError("ALREADY_COMPLETED")
        if criteria_hash != prereg["criteria_hash"]:
            raise RegistryError("CRITERIA_CHANGED_AFTER_PREREGISTRATION")
        if decision not in ("APPROVED", "REJECTED", "INCONCLUSIVE"):
            raise RegistryError("INVALID_DECISION")
        if variants_tested > prereg["variants_planned"]:
            raise RegistryError("MORE_VARIANTS_THAN_PREREGISTERED")
        if not reason.strip():
            raise RegistryError("REASON_REQUIRED")
        evaluated = [list(span[:2]) for span in prereg["periods"].values()]
        return self._append({"type": "COMPLETED", "experiment_id": experiment_id, "family": prereg["family"],
                             "variants_tested": int(variants_tested), "results": dict(results), "decision": decision,
                             "reason": reason, "criteria_hash": criteria_hash, "periods_examined": evaluated})

    def summary(self) -> dict[str, Any]:
        lines = self._lines()
        completed = [r for r in lines if r["type"] == "COMPLETED"]
        return {"preregistered": sum(1 for r in lines if r["type"] == "PREREGISTERED"), "completed": len(completed),
                "variants_tested": sum(r["variants_tested"] for r in completed),
                "approved": sum(1 for r in completed if r["decision"] == "APPROVED"),
                "rejected": sum(1 for r in completed if r["decision"] == "REJECTED"),
                "inconclusive": sum(1 for r in completed if r["decision"] == "INCONCLUSIVE")}
