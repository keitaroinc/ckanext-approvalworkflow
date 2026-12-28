import pytest
from bs4 import BeautifulSoup

from ckan.tests import factories

CORE_OPTIONS = [
    "Relevance", "Name Ascending", "Name Descending", "Last Modified"]
APPROVAL_OPTIONS = ["Rejected", "Review Pending"]


@pytest.fixture
def user():
    return {"Authorization": factories.UserWithToken()["token"]}


def sort_options(response):
    """The "Order by" options of the search page: {label: value}."""
    assert response.status_code == 200
    soup = BeautifulSoup(response.body, "html.parser")
    selects = soup.find_all(id="field-order-by")
    assert len(selects) == 1
    options = selects[0].find_all("option")
    return {option.text.strip(): option["value"] for option in options}


def selected_option(response):
    soup = BeautifulSoup(response.body, "html.parser")
    select = soup.find("select", id="field-order-by")
    return select.find("option", selected=True).text.strip()


def dataset_titles(response):
    soup = BeautifulSoup(response.body, "html.parser")
    return [heading.a.text.strip()
            for heading in soup.find_all(class_="dataset-heading")]


@pytest.mark.usefixtures("workflow_db")
class TestSortOptions:

    def test_logged_in_user_sees_approval_options(self, app, user):
        options = sort_options(app.get("/dataset/", headers=user))

        assert list(options) == CORE_OPTIONS + APPROVAL_OPTIONS

    def test_anonymous_user_sees_only_core_options(self, app):
        assert list(sort_options(app.get("/dataset/"))) == CORE_OPTIONS

    def test_options_stay_after_htmx_update(self, app, user):
        # CKAN 2.12 replaces only the results when a filter or the order
        # changes. CKAN 2.10 and 2.11 always send the whole page.
        response = app.get(
            "/dataset/", headers=dict(user, **{"HX-Request": "true"}))

        assert list(sort_options(response)) == CORE_OPTIONS + APPROVAL_OPTIONS

    @pytest.mark.parametrize("label,first", [
        ("Rejected", "Rejected dataset"),
        ("Review Pending", "Pending dataset"),
    ])
    def test_option_puts_its_datasets_first(self, app, user, label, first):
        # ckanext-scheming stores the approval_state field as an extra too
        for state in ("pending", "rejected", "approved"):
            factories.Dataset(
                title=f"{state.capitalize()} dataset",
                extras=[{"key": "approval_state", "value": state}])
        value = sort_options(app.get("/dataset/", headers=user))[label]

        response = app.get(
            "/dataset/", query_string={"sort": value}, headers=user)

        titles = dataset_titles(response)
        assert len(titles) == 3
        assert titles[0] == first
        assert selected_option(response) == label
