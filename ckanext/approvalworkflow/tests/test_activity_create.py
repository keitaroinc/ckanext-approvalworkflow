"""What approval_activity_create accepts, and what it answers."""
import pytest

import ckan.model as model
import ckan.plugins.toolkit as tk
from ckan.tests import factories


@pytest.fixture
def approval_db(with_plugins, clean_db, clean_index):
    """A clean database that also has the extension's own tables."""
    from ckanext.approvalworkflow.db import init_db

    init_db()


@pytest.fixture
def sysadmin(approval_db):
    return factories.SysadminWithToken()


@pytest.fixture
def editor(approval_db):
    return factories.UserWithToken()


@pytest.fixture
def dataset(editor):
    org = factories.Organization(
        users=[{"name": editor["name"], "capacity": "editor"}])
    return factories.Dataset(owner_org=org["id"])


def records():
    from ckanext.approvalworkflow.db import ApprovalWorkflowDataset

    return model.Session.query(ApprovalWorkflowDataset).all()


def call(app, action, user, **data):
    return app.post(f"/api/3/action/{action}", json=data,
                    headers={"Authorization": user["token"]})


def create(app, user, **data):
    return call(app, "approval_activity_create", user, **data)


@pytest.mark.parametrize("data", [
    {}, {"submitted_action": ""}, {"submitted_action": None},
    {"submitted_action": "published"}, {"submitted_action": "Approved"},
    {"submitted_action": ["approved"]}])
def test_wrong_or_missing_action(app, sysadmin, dataset, data):
    response = create(app, sysadmin, package_id=dataset["id"], **data)

    assert response.status_code == 409
    assert "submitted_action" in response.json["error"]
    assert records() == []


@pytest.mark.parametrize("status", ["pending", "approved", "rejected"])
def test_accepted_actions(app, sysadmin, dataset, status):
    response = create(app, sysadmin, package_id=dataset["id"], **{
        "submitted_action": status, "approval-notes": "a note"})

    assert response.status_code == 200
    record, = records()
    assert (record.status, record.approval_notes) == (status, "a note")


def test_notes_are_optional(app, editor, dataset):
    response = create(app, editor, package_id=dataset["id"],
                      submitted_action="pending")

    assert response.status_code == 200
    assert [record.approval_notes for record in records()] == [""]


def test_dataset_name_is_saved_as_its_id(app, editor, dataset):
    response = create(app, editor, package_id=dataset["name"], **{
        "submitted_action": "pending", "approval-notes": "a note"})

    assert response.status_code == 200
    assert [record.package_id for record in records()] == [dataset["id"]]
    page = app.get(f"/dataset/datasetapproval/activity/{dataset['name']}")
    assert "a note" in page.body


def test_records_can_be_read_by_dataset_name(app, editor, dataset):
    create(app, editor, package_id=dataset["id"], submitted_action="pending")

    response = call(app, "approval_activity_read", editor,
                    package_id=dataset["name"])

    assert response.status_code == 200
    assert len(response.json["result"]) == 1


@pytest.mark.parametrize("action", [
    "approval_activity_create", "approval_activity_read"])
def test_unknown_dataset(app, sysadmin, action):
    """CKAN skips the auth function, and its check, for sysadmins."""
    response = call(app, action, sysadmin, package_id="no-such-dataset",
                    submitted_action="pending")

    assert response.status_code == 404
    assert records() == []


def test_no_success_when_saving_fails(app, editor, dataset):
    # PostgreSQL cannot save a text with a NUL character
    response = create(app, editor, package_id=dataset["id"], **{
        "submitted_action": "pending", "approval-notes": "a\x00b"})

    assert response.status_code == 500
    assert response.json["success"] is False
    # The next request works again
    response = create(app, editor, package_id=dataset["id"],
                      submitted_action="pending")
    assert response.status_code == 200
    assert len(records()) == 1


def test_caller_can_go_on_after_a_failure(app, sysadmin, dataset):
    """In the same request, where CKAN has not cleaned up yet."""
    with app.flask_app.test_request_context():
        tk.g.user = sysadmin["name"]
        tk.g.userobj = model.User.get(sysadmin["id"])

        with pytest.raises(ValueError):
            tk.get_action("approval_activity_create")(
                {"user": sysadmin["name"]},
                {"package_id": dataset["id"], "submitted_action": "pending",
                 "approval-notes": "a\x00b"})

        assert records() == []
