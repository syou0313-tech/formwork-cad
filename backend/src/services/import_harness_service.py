"""Internal, opt-in persisted stage harness. Never writes formal Members.

Every public operation owns a fresh transaction. No network/AI call occurs
under the row lock. Production API/Celery wiring is intentionally absent.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import asdict
from datetime import timedelta
from typing import Callable
from uuid import UUID, uuid4

from sqlalchemy import func, select
from src.db.models import Drawing, Floor, ImportCandidate, ImportSession, Project, User
from src.services.import_harness_contract import (
    STAGES, Limits, canonical_digest, canonical_json, dependencies,
    input_fingerprint, validate_artifact, validate_sha256, validate_stage, validate_unit_id,
)

MAX_UNITS = 100
MAX_TOTAL_ATTEMPTS = 100
MAX_CHECKPOINT_BYTES = 2 * 1024 * 1024


class HarnessStateError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class ImportHarnessService:
    def __init__(self, session_factory, *, validators: dict[str, Callable], execution_versions: dict, limits: Limits | None = None,
                 context_validators: dict[str, Callable] | None = None):
        if set(validators) != set(STAGES) or not all(callable(v) for v in validators.values()):
            raise HarnessStateError("VALIDATORS_REQUIRED")
        if not isinstance(execution_versions,dict) or set(execution_versions) != set(STAGES):
            raise HarnessStateError("EXECUTION_VERSIONS_REQUIRED")
        for spec in execution_versions.values():
            if not isinstance(spec,dict) or set(spec) != {"prompt","handler","validator","schema"}:
                raise HarnessStateError("EXECUTION_VERSIONS_REQUIRED")
            for version in spec.values():
                validate_unit_id(version)
        if context_validators is not None and (not isinstance(context_validators, dict)
                or set(context_validators) != set(STAGES)
                or not all(callable(v) for v in context_validators.values())):
            raise HarnessStateError("CONTEXT_VALIDATORS_REQUIRED")
        self.context_validators = dict(context_validators or {})
        self.execution_versions = deepcopy(execution_versions)
        self.factory = session_factory
        self.validators = dict(validators)
        self.limits = limits or Limits()

    async def _scope(self, db, *, organization_id, project_id, floor_id, drawing_id, actor_id,
                     source_sha256, page, page_count=None, allow_stale=False):
        project = (await db.execute(select(Project).where(Project.id == project_id,
            Project.organization_id == organization_id).with_for_update())).scalar_one_or_none()
        if project is None:
            raise HarnessStateError("NOT_FOUND")
        if not allow_stale and (project.settings or {}).get("status") == "approved":
            raise HarnessStateError("PROJECT_APPROVED")
        user = (await db.execute(select(User).where(User.id == actor_id,
            User.organization_id == organization_id).with_for_update())).scalar_one_or_none()
        if user is None or user.is_active is not True or user.role not in ("owner", "admin", "member"):
            raise HarnessStateError("ACTOR_FORBIDDEN")
        if allow_stale:
            return None  # Authorized history/stop never requires the old source to still exist.
        floor = (await db.execute(select(Floor).where(Floor.id == floor_id,
            Floor.project_id == project_id).with_for_update())).scalar_one_or_none()
        drawing = (await db.execute(select(Drawing).where(Drawing.id == drawing_id,
            Drawing.project_id == project_id).with_for_update())).scalar_one_or_none()
        if floor is None or drawing is None:
            raise HarnessStateError("SOURCE_NOT_FOUND")
        if (drawing.content_sha256 != source_sha256 or type(page) is not int
                or not 1 <= page <= drawing.page_count
                or (page_count is not None and page_count != drawing.page_count)):
            raise HarnessStateError("SOURCE_CHANGED")
        return drawing

    async def _locked(self, db, session_id, organization_id, actor_id, *, allow_stale=False,
                      _correspondence_access=False):
        row = (await db.execute(select(ImportSession).where(ImportSession.id == session_id,
            ImportSession.organization_id == organization_id))).scalar_one_or_none()
        if row is None:
            raise HarnessStateError("NOT_FOUND")
        if "correspondence" in (row.extraction_metadata or {}) and not _correspondence_access:
            raise HarnessStateError("LINKED_CHECKPOINT_REQUIRES_GUARDED_ACCESS")
        state = deepcopy((row.extraction_metadata or {}).get("harness"))
        if not isinstance(state, dict) or state.get("version") != 1:
            raise HarnessStateError("UNSUPPORTED_SESSION")
        await self._scope(db, organization_id=organization_id, project_id=row.project_id,
            floor_id=row.floor_id, drawing_id=row.drawing_id, actor_id=actor_id,
            source_sha256=row.source_sha256, page=row.page, page_count=state["manifest"]["page_count"], allow_stale=allow_stale)
        # Lock order is always project then session. Re-read after another writer.
        row = (await db.execute(select(ImportSession).where(ImportSession.id == session_id,
            ImportSession.organization_id == organization_id).with_for_update()
            .execution_options(populate_existing=True))).scalar_one()
        # Recheck after the project/session locks: a concurrent binding may
        # have committed while this operation waited on the project lock.
        if "correspondence" in (row.extraction_metadata or {}) and not _correspondence_access:
            raise HarnessStateError("LINKED_CHECKPOINT_REQUIRES_GUARDED_ACCESS")
        state = deepcopy((row.extraction_metadata or {})["harness"])
        if not allow_stale and state["manifest"]["limits"] != asdict(self.limits):
            raise HarnessStateError("LIMITS_CHANGED")
        if not allow_stale:
            manifest = state["manifest"]
            if manifest.get("context_validation", False) != bool(self.context_validators):
                raise HarnessStateError("CONTEXT_VALIDATION_CHANGED")
            if manifest.get("execution_versions") != self.execution_versions:
                raise HarnessStateError("EXECUTION_VERSION_CHANGED")
            if canonical_digest(manifest,limits=self.limits,kind="input") != state["manifest_digest"]:
                raise HarnessStateError("CHECKPOINT_CORRUPT")
            context = {"organization_id":str(row.organization_id), "project_id":str(row.project_id),
                "floor_id":str(row.floor_id), "drawing_id":str(row.drawing_id),
                "actor_id":str(row.created_by), "source_sha256":row.source_sha256,"page":row.page,"mode":row.mode}
            if any(manifest.get(key) != value for key,value in context.items()):
                raise HarnessStateError("SESSION_CONTEXT_CHANGED")
            if set(state["units"]) != {f"{stage}:{unit}" for stage,ids in manifest["units"].items() for unit in ids}:
                raise HarnessStateError("CHECKPOINT_CORRUPT")
            if any(state["units"][f"{stage}:{unit}"].get("stage") != stage
                   or state["units"][f"{stage}:{unit}"].get("unit_id") != unit
                   for stage,ids in manifest["units"].items() for unit in ids):
                raise HarnessStateError("CHECKPOINT_CORRUPT")
        if not allow_stale:
            completed_match = [unit for unit in state["units"].values()
                               if unit["stage"] == "match" and unit["status"] == "COMPLETED"]
            if completed_match:
                expected = completed_match[0]["artifact"]["payload"]["candidates"]
                candidates = (await db.execute(select(ImportCandidate).where(
                    ImportCandidate.session_id == row.id).order_by(ImportCandidate.ordinal)
                    .with_for_update())).scalars().all()
                if len(candidates) != len(expected) or any(
                    candidate.ordinal != index or candidate.human_corrected
                    or candidate.reviewed_by is not None or candidate.requires_review is not True
                    or candidate.version != 1 or candidate.original_payload != expected[index]
                    or candidate.candidate_payload != expected[index]
                    for index, candidate in enumerate(candidates)
                ):
                    raise HarnessStateError("HUMAN_REVIEW_CHANGED_NEW_SESSION_REQUIRED")
        now = (await db.execute(select(func.clock_timestamp()))).scalar_one()
        if not allow_stale and row.expires_at is not None and row.expires_at <= now:
            raise HarnessStateError("SESSION_EXPIRED")
        return row, state, now

    def _save(self, row, state):
        # Whole-session budget also prevents individually valid outputs from growing forever.
        budget = Limits(max_input_bytes=MAX_CHECKPOINT_BYTES, max_output_bytes=MAX_CHECKPOINT_BYTES,
                        max_items=100000, max_depth=32,
                        max_attempts=self.limits.max_attempts, lease_seconds=self.limits.lease_seconds)
        canonical_json(state, limits=budget, kind="output")
        row.extraction_metadata = {**(row.extraction_metadata or {}), "harness": deepcopy(state)}
        row.version += 1
        row.status = ("CANCELLED" if state["cancelled"] else "INCOMPLETE" if state["paused"] else
            "REVIEW_READY" if all(u["status"] == "COMPLETED" for u in state["units"].values()) else
            "INCOMPLETE" if any(u["status"] in ("FAILED", "REVIEW_REQUIRED", "INTERRUPTED") for u in state["units"].values()) else
            "EXTRACTING" if any(u["status"] == "RUNNING" for u in state["units"].values()) else "PENDING")

    @staticmethod
    def _view(row, state):
        return {"session_id": str(row.id), "version": row.version, "status": row.status,
                "generation": state["generation"], "manifest_digest": state["manifest_digest"],
                "total_attempts": state["total_attempts"], "units": deepcopy(state["units"])}

    async def start(self, *, session_id: UUID, organization_id: UUID, project_id: UUID,
                    floor_id: UUID, drawing_id: UUID, actor_id: UUID, source_sha256: str,
                    page: int, prompt_versions: dict, schema_version: str,
                    units: dict[str, list[str]], mode="append"):
        validate_sha256(source_sha256)
        if not isinstance(units,dict) or not isinstance(prompt_versions,dict) or set(units) != set(STAGES) or set(prompt_versions) != set(STAGES) or mode not in ("append", "replace"):
            raise HarnessStateError("INVALID_PLAN")
        if any(not isinstance(ids, list) or not ids for ids in units.values()):
            raise HarnessStateError("INVALID_UNITS")
        if len(units["match"]) != 1:
            raise HarnessStateError("ONE_MATCH_UNIT_REQUIRED")
        if any(prompt_versions[stage] != self.execution_versions[stage]["prompt"]
               or schema_version != self.execution_versions[stage]["schema"] for stage in STAGES):
            raise HarnessStateError("EXECUTION_VERSION_CHANGED")
        if sum(map(len, units.values())) > MAX_UNITS:
            raise HarnessStateError("TOO_MANY_UNITS")
        for stage, ids in units.items():
            for unit in ids:
                validate_unit_id(unit)
            if len(ids) != len(set(ids)):
                raise HarnessStateError("INVALID_UNITS")
            input_fingerprint(stage=stage,unit_id=ids[0],source_sha256=source_sha256,
                prompt_version=prompt_versions[stage],schema_version=schema_version,material_input={},limits=self.limits)
        async with self.factory() as db, db.begin():
            drawing = await self._scope(db, organization_id=organization_id, project_id=project_id,
                floor_id=floor_id, drawing_id=drawing_id, actor_id=actor_id,
                source_sha256=source_sha256, page=page)
            manifest = {"organization_id": str(organization_id), "project_id": str(project_id),
                "floor_id": str(floor_id), "drawing_id": str(drawing_id), "actor_id": str(actor_id),
                "source_sha256": source_sha256, "page": page, "page_count": drawing.page_count,
                "prompt_versions": prompt_versions, "schema_version": schema_version,
                "units": units, "mode": mode, "limits": asdict(self.limits),
                "execution_versions": self.execution_versions}
            if self.context_validators:
                manifest["context_validation"] = True
            digest = canonical_digest(manifest, limits=self.limits, kind="input")
            previous = (await db.execute(select(ImportSession).where(ImportSession.id == session_id)
                .with_for_update())).scalar_one_or_none()
            if previous is not None:
                if "correspondence" in (previous.extraction_metadata or {}):
                    raise HarnessStateError("LINKED_CHECKPOINT_REQUIRES_GUARDED_ACCESS")
                state = (previous.extraction_metadata or {}).get("harness") or {}
                if previous.organization_id != organization_id or state.get("manifest_digest") != digest:
                    raise HarnessStateError("START_CONFLICT")
                return self._view(previous, state)
            now = (await db.execute(select(func.clock_timestamp()))).scalar_one()
            state = {"version": 1, "manifest": deepcopy(manifest), "manifest_digest": digest,
                     "generation": 1, "paused": False, "cancelled": False, "total_attempts": 0,
                     "units": {f"{stage}:{unit}": {"stage": stage, "unit_id": unit, "status": "PENDING",
                         "attempts": 0, "token": None, "input_fingerprint": None}
                         for stage in STAGES for unit in units[stage]}}
            row = ImportSession(id=session_id, organization_id=organization_id, project_id=project_id,
                floor_id=floor_id, drawing_id=drawing_id, created_by=actor_id, source_sha256=source_sha256,
                page=page, mode=mode, version=1, status="PENDING", expires_at=now+timedelta(hours=24),
                extraction_metadata={"harness": state}, owns_source=False)
            db.add(row)
            await db.flush()
            return self._view(row, state)

    @staticmethod
    def _unit(state, stage, unit_id):
        validate_stage(stage); validate_unit_id(unit_id)
        unit = state["units"].get(f"{stage}:{unit_id}")
        if unit is None:
            raise HarnessStateError("UNIT_NOT_PLANNED")
        return unit

    @staticmethod
    def _active(state):
        if state["cancelled"] or state["paused"]:
            raise HarnessStateError("SESSION_STOPPED")

    def _dependencies(self, state, stage, validated=None):
        results = {}
        validated = set() if validated is None else validated
        for key, unit in state["units"].items():
            if unit["stage"] in dependencies(stage):
                if unit["status"] != "COMPLETED":
                    raise HarnessStateError("DEPENDENCY_INCOMPLETE")
                actual = canonical_digest(unit["artifact"], limits=self.limits, kind="output")
                if actual != unit["output_digest"]:
                    raise HarnessStateError("CHECKPOINT_CORRUPT")
                self._validate_saved_unit(state, unit, validated)
                results[key] = {"digest": actual, "payload": deepcopy(unit["artifact"]["payload"])}
        return results

    def _validate_saved_unit(self, state, unit, validated=None):
        """Revalidate contextual checkpoints, including self-consistent edited digests."""
        if not self.context_validators:
            return  # Backward-compatible generic phase-2 harness.
        validated = set() if validated is None else validated
        key = (unit["stage"], unit["unit_id"])
        if key in validated:
            return
        manifest = state["manifest"]
        deps = self._dependencies(state, unit["stage"], validated)
        actual_input = input_fingerprint(stage=unit["stage"], unit_id=unit["unit_id"],
            source_sha256=manifest["source_sha256"],
            prompt_version=manifest["prompt_versions"][unit["stage"]],
            schema_version=manifest["schema_version"], material_input=unit["material_input"],
            dependency_digests={k: v["digest"] for k, v in deps.items()}, limits=self.limits)
        if actual_input != unit["input_fingerprint"]:
            raise HarnessStateError("CHECKPOINT_CORRUPT")
        artifact = validate_artifact(unit["artifact"], expected_fingerprint=actual_input, limits=self.limits)
        if canonical_digest(artifact, limits=self.limits, kind="output") != unit["output_digest"]:
            raise HarnessStateError("CHECKPOINT_CORRUPT")
        context = {"source_sha256": manifest["source_sha256"], "stage": unit["stage"],
            "unit_id": unit["unit_id"], "page": manifest["page"], "page_count": manifest["page_count"],
            "material": deepcopy(unit["material_input"]),
            "dependencies": deepcopy(deps)}
        issues = self.validators[unit["stage"]](deepcopy(artifact["payload"]))
        contextual = self.context_validators[unit["stage"]](deepcopy(artifact["payload"]), context)
        if not isinstance(issues, list) or not isinstance(contextual, list) or issues or contextual or artifact["unresolved"]:
            raise HarnessStateError("CHECKPOINT_CORRUPT")
        validated.add(key)

    async def claim(self, *, session_id, organization_id, actor_id, stage, unit_id, material_input):
        canonical_json(material_input, limits=self.limits, kind="input")
        async with self.factory() as db, db.begin():
            row, state, now = await self._locked(db, session_id, organization_id, actor_id)
            self._active(state)
            unit = self._unit(state, stage, unit_id)
            deps = self._dependencies(state, stage)
            manifest = state["manifest"]
            # The full material plus actual predecessor output must fit the next call.
            call_input = {"material": material_input, "dependencies": deps}
            canonical_json(call_input, limits=self.limits, kind="input")
            fingerprint = input_fingerprint(stage=stage, unit_id=unit_id, source_sha256=row.source_sha256,
                prompt_version=manifest["prompt_versions"][stage], schema_version=manifest["schema_version"],
                material_input=material_input, dependency_digests={key: value["digest"] for key,value in deps.items()},
                limits=self.limits)
            if unit["input_fingerprint"] not in (None, fingerprint):
                raise HarnessStateError("INPUT_CHANGED_NEW_SESSION_REQUIRED")
            if unit["status"] == "COMPLETED":
                self._validate_saved_unit(state, unit)
                if canonical_digest(unit["artifact"],limits=self.limits,kind="output") != unit["output_digest"]:
                    raise HarnessStateError("CHECKPOINT_CORRUPT")
                return {"cached": True, "artifact": deepcopy(unit["artifact"])}
            if unit["status"] in ("RUNNING", "REVIEW_REQUIRED"):
                raise HarnessStateError("UNIT_BUSY_OR_REVIEW_REQUIRED")
            if unit["attempts"] >= self.limits.max_attempts or state["total_attempts"] >= MAX_TOTAL_ATTEMPTS:
                raise HarnessStateError("ATTEMPT_BUDGET_EXCEEDED")
            unit.update(status="RUNNING", attempts=unit["attempts"]+1, token=str(uuid4()),
                input_fingerprint=fingerprint, material_input=deepcopy(material_input), generation=state["generation"],
                lease_until=(now+timedelta(seconds=self.limits.lease_seconds)).isoformat(), error_code=None)
            state["total_attempts"] += 1
            self._save(row,state)
            return {"cached": False, "token": unit["token"], "generation": state["generation"],
                    "input_fingerprint": fingerprint, "input": deepcopy(call_input), "version": row.version,
                    "page": row.page, "page_count": manifest["page_count"]}

    def _fence(self, state, unit, token, generation, now, *, allow_completed=False):
        self._active(state)
        if unit["token"] != token or state["generation"] != generation or unit.get("generation") != generation:
            raise HarnessStateError("STALE_ATTEMPT")
        if allow_completed and unit["status"] in ("COMPLETED", "REVIEW_REQUIRED"):
            return
        if unit["status"] != "RUNNING":
            raise HarnessStateError("UNIT_NOT_RUNNING")
        from datetime import datetime
        if datetime.fromisoformat(unit["lease_until"]) <= now:
            raise HarnessStateError("LEASE_EXPIRED")

    async def complete(self, *, session_id, organization_id, actor_id, stage, unit_id, token, generation, artifact):
        async with self.factory() as db, db.begin():
            row,state,now = await self._locked(db,session_id,organization_id,actor_id)
            unit = self._unit(state,stage,unit_id)
            self._fence(state,unit,token,generation,now,allow_completed=True)
            normalized = validate_artifact(artifact, expected_fingerprint=unit["input_fingerprint"], limits=self.limits)
            digest = canonical_digest(normalized, limits=self.limits, kind="output")
            if unit["status"] in ("COMPLETED", "REVIEW_REQUIRED"):
                if digest != unit["output_digest"]:
                    raise HarnessStateError("COMPLETION_CONFLICT")
                if unit["status"] == "COMPLETED":
                    self._validate_saved_unit(state, unit)
                return self._view(row,state)
            deps = self._dependencies(state,stage)
            manifest = state["manifest"]
            actual_input = input_fingerprint(stage=stage,unit_id=unit_id,source_sha256=row.source_sha256,
                prompt_version=manifest["prompt_versions"][stage],schema_version=manifest["schema_version"],
                material_input=unit["material_input"],dependency_digests={key:value["digest"] for key,value in deps.items()},
                limits=self.limits)
            if actual_input != unit["input_fingerprint"]:
                raise HarnessStateError("CHECKPOINT_CORRUPT")
            issues = self.validators[stage](deepcopy(normalized["payload"]))
            if stage in self.context_validators:
                # This context is reconstructed from locked persisted inputs, never
                # supplied by a model or completion caller. Direct complete() must
                # cross the same provenance gate as an adapter handler.
                context = {"source_sha256": row.source_sha256, "stage": stage,
                    "unit_id": unit_id, "page": row.page, "page_count": manifest["page_count"],
                    "material": deepcopy(unit["material_input"]),
                    "dependencies": deepcopy(deps)}
                contextual = self.context_validators[stage](deepcopy(normalized["payload"]), context)
                if not isinstance(contextual, list) or any(not isinstance(x, str)
                        or not x.strip() or len(x) > 200 for x in contextual):
                    raise HarnessStateError("INVALID_VALIDATOR_RESULT")
                if isinstance(issues, list):
                    issues = [*issues, *contextual]
            if not isinstance(issues,list) or any(not isinstance(x,str) or not x.strip() or len(x)>200 for x in issues):
                raise HarnessStateError("INVALID_VALIDATOR_RESULT")
            canonical_json(issues,limits=self.limits,kind="output")
            unresolved = list(dict.fromkeys([*normalized["unresolved"],*issues]))
            if stage == "match" and not unresolved:
                await self._persist_candidates(db,row,normalized["payload"])
            unit.update(artifact=normalized,output_digest=digest,validation_issues=unresolved,
                status="REVIEW_REQUIRED" if unresolved else "COMPLETED")
            self._save(row,state)
            return self._view(row,state)

    async def _persist_candidates(self, db, row, payload):
        candidates = payload.get("candidates")
        if not isinstance(candidates,list) or not candidates or len(candidates)>self.limits.max_items:
            raise HarnessStateError("INVALID_CANDIDATES")
        previous = (await db.execute(select(ImportCandidate).where(ImportCandidate.session_id==row.id)
            .with_for_update())).scalars().all()
        if previous:
            raise HarnessStateError("CANDIDATE_CONFLICT")
        forbidden={"is_confirmed","is_locked","is_locked_by_approval","human_corrected","reviewed_by","requires_review"}
        for ordinal, candidate in enumerate(candidates):
            if (not isinstance(candidate,dict) or forbidden.intersection(candidate)
                or not isinstance(candidate.get("type"),str) or not 1<=len(candidate["type"])<=16
                or not isinstance(candidate.get("name"),str) or not 1<=len(candidate["name"])<=255):
                raise HarnessStateError("INVALID_CANDIDATE")
            db.add(ImportCandidate(session_id=row.id,ordinal=ordinal,member_type=candidate["type"],
                name=candidate["name"],original_payload=deepcopy(candidate),candidate_payload=deepcopy(candidate),
                requires_review=True,review_reasons=["原図と値別根拠の確認が必要です"],human_corrected=False,version=1))
        await db.flush()

    async def fail(self, *, session_id,organization_id,actor_id,stage,unit_id,token,generation,error_code="E_STAGE_HANDLER"):
        if not isinstance(error_code,str) or not error_code.startswith("E_") or len(error_code)>100:
            raise HarnessStateError("INVALID_ERROR_CODE")
        async with self.factory() as db, db.begin():
            row,state,now=await self._locked(db,session_id,organization_id,actor_id)
            unit=self._unit(state,stage,unit_id); self._fence(state,unit,token,generation,now)
            unit.update(status="FAILED",error_code=error_code); self._save(row,state)
            return self._view(row,state)

    async def control(self, *, session_id,organization_id,actor_id,expected_version,action):
        if action not in ("pause","resume","cancel"):
            raise HarnessStateError("INVALID_ACTION")
        async with self.factory() as db, db.begin():
            row,state,now=await self._locked(db,session_id,organization_id,actor_id,allow_stale=action in ("pause","cancel"))
            if row.version != expected_version:
                raise HarnessStateError("VERSION_CONFLICT")
            if state["cancelled"]:
                raise HarnessStateError("SESSION_CANCELLED")
            if action=="resume" and not state["paused"]:
                raise HarnessStateError("NOT_PAUSED")
            state["generation"]+=1;state["paused"]=action=="pause";state["cancelled"]=action=="cancel"
            for unit in state["units"].values():
                if unit["status"]=="RUNNING":
                    unit.update(status="INTERRUPTED",token=None,error_code="E_INTERRUPTED")
            self._save(row,state)
            return self._view(row,state)

    async def recover_expired(self, *,session_id,organization_id,actor_id,stage,unit_id,token):
        from datetime import datetime
        async with self.factory() as db, db.begin():
            row,state,now=await self._locked(db,session_id,organization_id,actor_id);self._active(state)
            unit=self._unit(state,stage,unit_id)
            if unit["status"]!="RUNNING" or unit["token"]!=token or datetime.fromisoformat(unit["lease_until"])>now:
                raise HarnessStateError("RECOVERY_CONFLICT")
            unit.update(status="FAILED",token=None,error_code="E_LEASE_EXPIRED")
            self._save(row,state);return self._view(row,state)

    async def inspect(self, *,session_id,organization_id,actor_id):
        async with self.factory() as db, db.begin():
            row,state,_=await self._locked(db,session_id,organization_id,actor_id,allow_stale=True)
            return self._view(row,state)

    async def execute_unit(self, *,handler,session_id,organization_id,actor_id,stage,unit_id,material_input):
        args=dict(session_id=session_id,organization_id=organization_id,actor_id=actor_id,stage=stage,unit_id=unit_id)
        claim=await self.claim(**args,material_input=material_input)
        if claim["cached"]:
            return claim
        fence={"token":claim["token"],"generation":claim["generation"]}
        try:
            # Explicit handler only; there is no model selection or external send here.
            output=await asyncio.wait_for(handler(deepcopy(claim)),timeout=max(1,self.limits.lease_seconds-1))
        except Exception:
            await self.fail(**args,**fence,error_code="E_STAGE_HANDLER")
            raise
        try:
            return await self.complete(**args,**fence,artifact=output)
        except Exception:
            # Rejected output is not a successful checkpoint; retain a bounded
            # diagnostic. If cancelled/superseded, the newer state wins.
            try:
                await self.fail(**args,**fence,error_code="E_STAGE_OUTPUT")
            except HarnessStateError:
                pass
            raise


    async def retry_unit(self, *,handler,session_id,organization_id,actor_id,stage,unit_id):
        # A new process can recover the exact input without conversational memory.
        view=await self.inspect(session_id=session_id,organization_id=organization_id,actor_id=actor_id)
        unit=view["units"].get(f"{validate_stage(stage)}:{validate_unit_id(unit_id)}")
        if unit is None or "material_input" not in unit:
            raise HarnessStateError("MISSING_SAVED_INPUT")
        return await self.execute_unit(handler=handler,session_id=session_id,organization_id=organization_id,
            actor_id=actor_id,stage=stage,unit_id=unit_id,material_input=deepcopy(unit["material_input"]))
