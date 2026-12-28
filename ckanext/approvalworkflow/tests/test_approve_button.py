"""Who sees Approve Dataset in the menu of a dataset."""
import pytest
from bs4 import BeautifulSoup

from ckan.tests import factories

ALL_DATASETS = "2"
PER_ORGANIZATION = "3"


@pytest.fixture
def approval_db(with_plugins, clean_db, clean_index):
    """A clean database that also has the extension's own tables."""
    from ckanext.approvalworkflow.db import init_db

    init_db()


@pytest.fixture
def users(approval_db):
    """One user for each role, all with API tokens."""
    return {
        "sysadmin": factories.SysadminWithToken(),
        "admin": factories.UserWithToken(),
        "editor": factories.UserWithToken(),
        "member": factories.UserWithToken(),
        "anonymous": None,
    }


@pytest.fixture
def org(users):
    return factories.Organization(users=[
        {"name": users[role]["name"], "capacity": role}
        for role in ("admin", "editor", "member")])


@pytest.fixture
def dataset(org):
    return factories.Dataset(owner_org=org["id"])


def activate(option, org=None):
    """Save the global settings, and those of one organization."""
    from ckanext.approvalworkflow import db

    workflow = db.ApprovalWorkflow()
    workflow.active = True
    workflow.approval_workflow_active = option
    workflow.save()
    if org:
        settings = db.ApprovalWorkflowOrganization()
        settings.active = True
        settings.organization_id = org["id"]
        settings.org_approval_workflow_active = "2"
        settings.save()


def menu(app, user, dataset):
    """The entries of the Dataset Approval menu that the user sees."""
    response = app.get(
        f"/dataset/{dataset['name']}",
        headers={"Authorization": user["token"]} if user else {})
    assert response.status_code == 200
    page = BeautifulSoup(response.body, "html.parser")
    return [entry.text.strip() for entry in page.select(".dropdown-item")
            if entry.text.strip() in ("Request Review", "Approve Dataset")]


BOTH = ["Request Review", "Approve Dataset"]
EXPECTED = [("sysadmin", BOTH), ("admin", BOTH),
            ("editor", ["Request Review"]), ("member", []), ("anonymous", [])]


@pytest.mark.parametrize("role,entries", EXPECTED)
def test_active_for_all_datasets(app, users, dataset, role, entries):
    activate(ALL_DATASETS)

    assert menu(app, users[role], dataset) == entries


@pytest.mark.parametrize("role,entries", EXPECTED)
def test_active_per_organization(app, users, org, dataset, role, entries):
    activate(PER_ORGANIZATION, org)

    assert menu(app, users[role], dataset) == entries


def test_not_active_for_this_organization(app, users, dataset):
    activate(PER_ORGANIZATION, factories.Organization())

    assert menu(app, users["admin"], dataset) == []


def test_admin_of_another_organization(app, users, dataset):
    activate(ALL_DATASETS)
    factories.Organization(
        users=[{"name": users["editor"]["name"], "capacity": "admin"}])

    assert menu(app, users["editor"], dataset) == ["Request Review"]


@pytest.mark.ckan_config("ckan.auth.create_unowned_dataset", True)
@pytest.mark.ckan_config("ckan.auth.create_dataset_if_not_in_organization", True)
def test_without_organization(app, users, org):
    """Only sysadmins can approve, as in the approve page."""
    activate(ALL_DATASETS)
    dataset = factories.Dataset()

    assert menu(app, users["admin"], dataset) == ["Request Review"]
    assert menu(app, users["sysadmin"], dataset) == BOTH


def test_link_opens_the_approve_page(app, users, dataset):
    activate(ALL_DATASETS)
    headers = {"Authorization": users["admin"]["token"]}
    page = BeautifulSoup(
        app.get(f"/dataset/{dataset['name']}", headers=headers).body,
        "html.parser")
    link, = [link["href"] for link in page.select("a.dropdown-item")
             if link.text.strip() == "Approve Dataset"]

    response = app.get(link, headers=headers)

    assert response.status_code == 200
    assert 'value="approved"' in response.body
