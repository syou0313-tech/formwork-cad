"""Synthetic adapter tests. DB tests run only in the parent's disposable runner."""
from copy import deepcopy
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from asyncpg.pgproto.pgproto import UUID as DriverUUID

from src.db.models import Drawing, Floor, ImportCandidate, ImportSession, Member, Project, User
from src.services.drawing_correspondence_adapter import (
    ADAPTER_VERSION, MAX_LINKED_DOCUMENTS, DrawingCorrespondenceAdapter,
    validate_linked_source_request,
)
from src.services.import_harness_contract import (
    HarnessContractError, Limits, canonical_digest,
)
from src.services.import_harness_service import HarnessStateError

SOURCE = "a" * 64
DOC = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def empty_request():
    return {
        "member_types": [], "instances": [], "trusted_evidence": [],
        "source_manifest": [{
            "document_id": DOC, "source_sha256": SOURCE, "page_count": 2,
            "revision_id": "R1", "scope_id": "building-A",
        }],
    }


def test_request_validation_is_detached_and_preserves_unknown_context():
    request = empty_request()
    request["source_manifest"][0]["revision_id"] = None
    request["source_manifest"][0]["scope_id"] = None
    result = validate_linked_source_request(request)
    assert result == request and result is not request
    result["source_manifest"][0]["page_count"] = 99
    assert request["source_manifest"][0]["page_count"] == 2


@pytest.mark.parametrize("field,value,code", [
    ("document_id", "unbound-model-document", "invalid_database_id"),
    ("document_id", DOC.upper(), "noncanonical_database_id"),
    ("document_id", None, "invalid_database_id"),
    ("source_sha256", "a" * 63, "invalid_sha256"),
    ("source_sha256", "A" * 64, "noncanonical_source_sha256"),
    ("page_count", True, "invalid_linked_page_count"),
    ("page_count", 0, "invalid_linked_page_count"),
    ("page_count", 100001, "invalid_linked_page_count"),
    ("scope_id", "", "invalid_linked_context"),
    ("revision_id", 42, "invalid_linked_context"),
])
def test_invalid_linked_source_manifest_fails_closed(field, value, code):
    request = empty_request()
    request["source_manifest"][0][field] = value
    with pytest.raises(HarnessContractError, match=code):
        validate_linked_source_request(request)


@pytest.mark.parametrize("same_sha", [False, True])
def test_duplicate_drawing_ids_are_rejected_even_with_new_source_hash(same_sha):
    request = empty_request()
    duplicate = deepcopy(request["source_manifest"][0])
    if not same_sha:
        duplicate["source_sha256"] = "b" * 64
    request["source_manifest"].append(duplicate)
    with pytest.raises(HarnessContractError, match="duplicate_linked_document"):
        validate_linked_source_request(request)


@pytest.mark.parametrize("amount", [0, MAX_LINKED_DOCUMENTS + 1])
def test_manifest_document_count_is_bounded(amount):
    request = empty_request()
    request["source_manifest"] = [
        {**request["source_manifest"][0], "document_id": str(UUID(int=i + 1))}
        for i in range(amount)
    ]
    with pytest.raises(HarnessContractError, match="linked_document_limit"):
        validate_linked_source_request(request)


@pytest.mark.parametrize("alteration", ["legacy", "extra", "missing", "wrong_array", "extra_manifest"])
def test_request_does_not_fill_in_missing_stage_three_context(alteration):
    request = empty_request()
    if alteration == "legacy":
        request = {"source_sha256": SOURCE, "evidence": [], "instances": []}
    elif alteration == "extra":
        request["approved"] = True
    elif alteration == "missing":
        request.pop("trusted_evidence")
    elif alteration == "wrong_array":
        request["instances"] = {}
    else:
        request["source_manifest"][0]["approved"] = True
    with pytest.raises(HarnessContractError):
        validate_linked_source_request(request)


def test_request_limits_apply_before_copy_or_database_access():
    with pytest.raises(HarnessContractError, match="byte_limit"):
        validate_linked_source_request(empty_request(), limits=Limits(max_input_bytes=32))


@pytest.mark.asyncio
async def test_malformed_request_never_opens_database():
    def forbidden():
        raise AssertionError("Invalid requests must not acquire a DB session")
    adapter = DrawingCorrespondenceAdapter(forbidden)
    scope = {key: uuid4() for key in ("organization_id", "project_id", "floor_id", "actor_id")}
    with pytest.raises(HarnessContractError, match="invalid_correspondence_request"):
        await adapter.propose(**scope, request={})


def _remap_documents(value, mapping):
    if type(value) is dict:
        return {
            key: mapping[item] if key == "document_id" else _remap_documents(item, mapping)
            for key, item in value.items()
        }
    if type(value) is list:
        return [_remap_documents(item, mapping) for item in value]
    return value


@pytest_asyncio.fixture
async def correspondence(async_db_session, test_organization, test_user):
    from test_drawing_correspondence import fixture
    request = fixture()
    mapping = {row["document_id"]: str(uuid4()) for row in request["source_manifest"]}
    request = _remap_documents(request, mapping)
    project = Project(id=uuid4(), organization_id=test_organization.id,
                      created_by=test_user.id, name="Synthetic linked drawings")
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.)
    async_db_session.add(project)
    await async_db_session.flush()
    drawings = [
        Drawing(id=UUID(item["document_id"]), project_id=project.id,
                filename=f"synthetic-{index}.pdf", mime="application/pdf",
                size_bytes=10, page_count=item["page_count"],
                path=f"/never-read/correspondence-{index}.pdf",
                content_sha256=item["source_sha256"])
        for index, item in enumerate(request["source_manifest"])
    ]
    async_db_session.add_all([floor, *drawings])
    await async_db_session.commit()
    factory = async_sessionmaker(async_db_session.bind, expire_on_commit=False)
    adapter = DrawingCorrespondenceAdapter(factory)
    scope = {"organization_id": test_organization.id, "project_id": project.id,
             "floor_id": floor.id, "actor_id": test_user.id}
    return adapter, factory, scope, request


@pytest.mark.asyncio
async def test_real_linked_rows_allow_only_unconfirmed_detached_proposal_and_replay(correspondence):
    adapter, factory, scope, request = correspondence
    original = deepcopy(request)
    statements = []
    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)
    event.listen(factory.kw["bind"].sync_engine, "before_cursor_execute", capture)
    try:
        artifact = await adapter.propose(**scope, request=request)
        replayed = await adapter.replay(**scope, request=request, artifact=artifact)
    finally:
        event.remove(factory.kw["bind"].sync_engine, "before_cursor_execute", capture)
    assert artifact == replayed and artifact is not replayed
    assert artifact["adapter_version"] == ADAPTER_VERSION
    assert artifact["requires_review"] is True
    assert artifact["source_check"] == "database_metadata_snapshot_only"
    assert artifact["persistence"] == "not_persisted"
    assert "no_automatic_invalidation_after_return" in artifact["limitations"]
    assert "not_approved_for_adoption" in artifact["limitations"]
    assert artifact["payload"]["confirmation"] == "unconfirmed"
    assert artifact["payload"]["authority"] == "proposal_only"
    for key, value in request.items():
        assert artifact["payload"][key] == value
    assert request == original
    assert len(statements) == 8 and all(sql.startswith("SELECT") for sql in statements)
    assert all("FOR SHARE" in sql for sql in statements)
    async with factory() as db:
        for model in (ImportCandidate, ImportSession, Member):
            assert (await db.execute(select(func.count()).select_from(model))).scalar_one() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("doc_index", [0, 1])
@pytest.mark.parametrize("change", ["sha", "pages", "missing_hash", "deleted"])
async def test_every_linked_source_is_rechecked_on_explicit_replay(correspondence, doc_index, change):
    adapter, factory, scope, request = correspondence
    artifact = await adapter.propose(**scope, request=request)
    drawing_id = UUID(request["source_manifest"][doc_index]["document_id"])
    async with factory() as db, db.begin():
        drawing = await db.get(Drawing, drawing_id)
        if change == "sha":
            drawing.content_sha256 = "9" * 64
        elif change == "pages":
            drawing.page_count += 1
        elif change == "missing_hash":
            drawing.content_sha256 = None
        else:
            await db.delete(drawing)
    code = "SOURCE_NOT_FOUND" if change == "deleted" else "SOURCE_CHANGED"
    with pytest.raises(HarnessStateError, match=code):
        await adapter.replay(**scope, request=request, artifact=artifact)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["inactive", "viewer", "project_approved"])
async def test_replay_rechecks_authority_and_project_approval(correspondence, change):
    adapter, factory, scope, request = correspondence
    artifact = await adapter.propose(**scope, request=request)
    async with factory() as db, db.begin():
        if change == "project_approved":
            (await db.get(Project, scope["project_id"])).settings = {"status": "approved"}
        else:
            actor = await db.get(User, scope["actor_id"])
            if change == "inactive":
                actor.is_active = False
            else:
                actor.role = "viewer"
    code = "PROJECT_APPROVED" if change == "project_approved" else "ACTOR_FORBIDDEN"
    with pytest.raises(HarnessStateError, match=code):
        await adapter.replay(**scope, request=request, artifact=artifact)


@pytest.mark.asyncio
@pytest.mark.parametrize("wrong", ["organization_id", "project_id", "floor_id", "actor_id"])
async def test_request_scope_cannot_substitute_an_unknown_authority(correspondence, wrong):
    adapter, _factory, scope, request = correspondence
    scope = {**scope, wrong: uuid4()}
    with pytest.raises(HarnessStateError):
        await adapter.propose(**scope, request=request)


@pytest.mark.asyncio
async def test_same_organization_drawing_from_another_project_is_not_allowed(correspondence):
    adapter, factory, scope, request = correspondence
    artifact = await adapter.propose(**scope, request=request)
    async with factory() as db, db.begin():
        project = Project(id=uuid4(), organization_id=scope["organization_id"],
                          created_by=scope["actor_id"], name="Other synthetic project")
        db.add(project)
        await db.flush()
        drawing = await db.get(Drawing, UUID(request["source_manifest"][-1]["document_id"]))
        drawing.project_id = project.id
    with pytest.raises(HarnessStateError, match="SOURCE_NOT_FOUND"):
        await adapter.replay(**scope, request=request, artifact=artifact)


@pytest.mark.asyncio
async def test_other_organization_actor_cannot_read_linked_proposal(correspondence, other_user):
    adapter, _factory, scope, request = correspondence
    with pytest.raises(HarnessStateError, match="ACTOR_FORBIDDEN"):
        await adapter.propose(**{**scope, "actor_id": other_user.id}, request=request)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["review", "payload", "scope", "version", "extra"])
async def test_replay_does_not_accept_self_consistent_forged_digest(correspondence, change):
    adapter, _factory, scope, request = correspondence
    artifact = await adapter.propose(**scope, request=request)
    altered = deepcopy(artifact)
    if change == "review":
        altered["requires_review"] = False
    elif change == "payload":
        altered["payload"]["confirmation"] = "approved"
        altered["payload_digest"] = canonical_digest(altered["payload"], kind="output")
    elif change == "scope":
        altered["scope"]["actor_id"] = str(uuid4())
    elif change == "version":
        altered["adapter_version"] = "obsolete-version"
    else:
        altered["approved"] = True
    with pytest.raises(HarnessStateError, match="CORRESPONDENCE_REPLAY_CHANGED"):
        await adapter.replay(**scope, request=request, artifact=altered)


@pytest.mark.asyncio
async def test_human_changed_original_request_does_not_reuse_old_proposal(correspondence):
    adapter, _factory, scope, request = correspondence
    artifact = await adapter.propose(**scope, request=request)
    corrected = deepcopy(request)
    corrected["trusted_evidence"][0]["text_quote"] += " corrected"
    with pytest.raises(HarnessStateError, match="CORRESPONDENCE_REPLAY_CHANGED"):
        await adapter.replay(**scope, request=corrected, artifact=artifact)


@pytest.mark.parametrize("identity_type", [UUID, DriverUUID])
def test_scope_accepts_database_uuid_subclasses_and_normalizes(identity_type):
    value = identity_type(DOC)
    assert isinstance(value, UUID)
    scope = DrawingCorrespondenceAdapter._scope_ids(
        **{key: value for key in ("organization_id", "project_id", "floor_id", "actor_id")}
    )
    assert all(type(identity) is UUID and str(identity) == DOC for identity in scope.values())


@pytest.mark.parametrize("identity", [DOC.upper(), DOC.replace("-", ""), "{" + DOC + "}",
                                     " " + DOC, True, 42, DOC.encode()])
def test_scope_uuid_compatibility_does_not_relax_string_or_type_guards(identity):
    scope = {key: uuid4() for key in ("organization_id", "project_id", "floor_id", "actor_id")}
    scope["organization_id"] = identity
    with pytest.raises(HarnessContractError):
        DrawingCorrespondenceAdapter._scope_ids(**scope)


@pytest.mark.parametrize("identity_type", [UUID, DriverUUID])
def test_manifest_remains_json_strings_only_even_for_database_uuids(identity_type):
    request = empty_request()
    request["source_manifest"][0]["document_id"] = identity_type(DOC)
    with pytest.raises(HarnessContractError, match="invalid_json_type"):
        validate_linked_source_request(request)
