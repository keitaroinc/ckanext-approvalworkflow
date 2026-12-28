"""The templates must work in both themes of CKAN 2.12."""
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

import ckan.plugins.toolkit as tk
from ckan.tests import factories

import ckanext.approvalworkflow
from ckanext.approvalworkflow.plugin import ApprovalworkflowPlugin

# Bootstrap 3 classes. No theme has CSS for all of them.
OLD_CLASSES = {"pull-left", "pull-right", "badge-inverse"}

THEMES = [
    pytest.param("templates", id="classic"),
    pytest.param("templates-midnight-blue", id="midnight-blue",
                 marks=pytest.mark.skipif(
                     not tk.check_ckan_version(min_version="2.12"),
                     reason="Midnight Blue is new in CKAN 2.12")),
]


@pytest.fixture(params=THEMES)
def theme(request, ckan_config, monkeypatch):
    public = request.param.replace("templates", "public")
    monkeypatch.setitem(
        ckan_config, "ckan.base_templates_folder", request.param)
    monkeypatch.setitem(ckan_config, "ckan.base_public_folder", public)
    return request.param


@pytest.fixture
def open_page(theme, workflow_db, app):
    """Open a page as a sysadmin.

    CKAN reads the theme when the plugins are loaded, so the order of the
    fixtures matters: theme, plugins, app.
    """
    headers = {"Authorization": factories.SysadminWithToken()["token"]}

    def open_url(url):
        response = app.get(url, headers=headers)
        assert response.status_code == 200
        # Be sure that the page really uses the theme
        template = app.flask_app.jinja_env.get_template("page.html")
        assert Path(template.filename).parent.name == theme
        return BeautifulSoup(response.body, "html.parser")
    return open_url


def activate_for(org):
    from ckanext.approvalworkflow.db import (
        ApprovalWorkflow, ApprovalWorkflowOrganization)

    workflow = ApprovalWorkflow()
    workflow.active = True
    workflow.approval_workflow_active = "3"
    workflow.save()
    settings = ApprovalWorkflowOrganization()
    settings.active = True
    settings.approval_workflow_id = workflow
    settings.organization_id = org["id"]
    settings.save()


def test_organizations_in_the_list_are_links(open_page):
    active, other = factories.Organization(), factories.Organization()
    activate_for(active)

    page = open_page("/organization/")

    for org in (active, other):
        name = page.find(["h2", "h3"], string=org["title"])
        item = name.find_parent("li")
        links = item.find_all("a", href=f"/organization/{org['name']}")
        assert len(links) == 1
        assert bool(item.find(class_="fa-line-chart")) == (org is active)


def test_private_badge_on_dataset_page(open_page):
    org = factories.Organization()
    dataset = factories.Dataset(owner_org=org["id"], private=True)

    page = open_page(f"/dataset/{dataset['name']}")

    badge = page.find(class_="dataset-private")
    assert {"badge", "bg-secondary", "float-end"} <= set(badge["class"])


@pytest.mark.parametrize("url", ["/dataset/", "/dataset/test-dataset"])
def test_pending_badge_is_readable(open_page, monkeypatch, url):
    # The field comes from ckanext-scheming, which is not installed here
    def set_state(self, context, pkg_dict):
        pkg_dict["approval_state"] = "pending"

    def set_state_in_results(self, search_results, search_params):
        for pkg_dict in search_results["results"]:
            pkg_dict["approval_state"] = "pending"
        return search_results

    monkeypatch.setattr(ApprovalworkflowPlugin, "after_dataset_show", set_state)
    monkeypatch.setattr(
        ApprovalworkflowPlugin, "after_dataset_search", set_state_in_results)
    org = factories.Organization()
    factories.Dataset(name="test-dataset", owner_org=org["id"])

    badges = open_page(url).find_all(class_="bg-warning")

    assert [badge.text.strip() for badge in badges] == ["Pending Approval"]
    # White text on the yellow of Midnight Blue is not readable
    assert "text-dark" in badges[0]["class"]


def test_buttons_of_approval_form(open_page):
    org = factories.Organization()
    dataset = factories.Dataset(owner_org=org["id"], private=True)

    page = open_page(f"/dataset/datasetapproval/{dataset['id']}")

    reject = page.find("button", value="rejected")
    approve = page.find("button", value="approved")
    assert "float-start" in reject["class"]
    assert "float-end" in approve["class"]
    # Without it the buttons stick out of the form
    assert "clearfix" in reject.find_parent("form").get("class", [])


def test_no_template_uses_old_bootstrap_classes():
    folder = Path(ckanext.approvalworkflow.__file__).parent / "templates"
    templates = list(folder.rglob("*.html"))
    assert templates

    found = {(path.name, name) for path in templates for name in OLD_CLASSES
             if name in path.read_text()}

    assert not found
