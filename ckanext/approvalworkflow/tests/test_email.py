"""The emails to the org admins, and the message after Request Review."""
from email import message_from_string, policy

import pytest
from bs4 import BeautifulSoup

from ckan.tests import factories, helpers

NO_ADMINS = "no organization admins to notify"

# CKAN 2.12 sets this to test.ckan.net for tests. The CKAN images use another
# site URL, so the test browser would lose the session with the messages.
keep_session = pytest.mark.ckan_config("SESSION_COOKIE_DOMAIN", None)


@pytest.fixture
def approval_db(with_plugins, clean_db, clean_index):
    """A clean database that also has the extension's own tables."""
    from ckanext.approvalworkflow.db import init_db

    init_db()


@pytest.fixture
def admin(approval_db):
    return factories.User(fullname="Ana Admin")


@pytest.fixture
def second_admin(approval_db):
    return factories.User()


@pytest.fixture
def editor(approval_db):
    return factories.UserWithToken()


@pytest.fixture
def org(admin, second_admin, editor):
    # The user who creates it is an admin too
    return factories.Organization(user=admin, title="Water & Energy", users=[
        {"name": admin["name"], "capacity": "admin"},
        {"name": second_admin["name"], "capacity": "admin"},
        {"name": editor["name"], "capacity": "editor"}])


@pytest.fixture
def dataset(org):
    return factories.Dataset(
        name="wells", title="Wells & Čaška <2026>", owner_org=org["id"])


def remove_member(org, user):
    sysadmin = factories.Sysadmin()
    helpers.call_action(
        "organization_member_delete", {"user": sysadmin["name"]},
        id=org["id"], username=user["name"])


def request_review(app, user, dataset):
    response = app.post(
        f"/dataset/datasetapproval/request_review/{dataset['id']}",
        headers={"Authorization": user["token"]})
    assert response.status_code == 200
    return BeautifulSoup(response.body, "html.parser")


def received(mail_server):
    """The emails that were really sent, by address."""
    return {
        recipient: message_from_string(message[3], policy=policy.default)
        for message in mail_server.get_smtp_messages()
        for recipient in message[2]}


def test_email(app, mail_server, admin, second_admin, editor, dataset):
    request_review(app, editor, dataset)

    mails = received(mail_server)
    assert set(mails) == {admin["email"], second_admin["email"]}
    mail = mails[admin["email"]]
    assert mail["Subject"] == "Review needed: Wells & Čaška <2026>"
    body = mail.get_content()
    assert body.startswith("Dear Ana Admin,")
    assert "within the Water & Energy organization" in body
    assert "/dataset/edit/wells" in body


def test_title_with_a_line_break(app, mail_server, admin, editor, org):
    dataset = factories.Dataset(title="Wells\nBcc: x", owner_org=org["id"])

    request_review(app, editor, dataset)

    mail = received(mail_server)[admin["email"]]
    assert mail["Subject"] == "Review needed: Wells Bcc: x"
    assert mail["Bcc"] is None


@keep_session
def test_message_after_the_request(app, mail_server, editor, dataset):
    page = request_review(app, editor, dataset)

    messages = [message.text.strip()
                for message in page.select(".flash-messages .alert")]
    assert messages == [
        "Dataset Wells & Čaška <2026> has been sent for review."]


def test_removed_admin_gets_no_email(
        app, mail_server, admin, second_admin, editor, org, dataset):
    remove_member(org, second_admin)

    request_review(app, editor, dataset)

    assert set(received(mail_server)) == {admin["email"]}


def test_admin_who_became_editor_gets_no_email(
        app, mail_server, admin, second_admin, editor, org, dataset):
    helpers.call_action("organization_member_create", id=org["id"],
                        username=second_admin["name"], role="editor")

    request_review(app, editor, dataset)

    assert set(received(mail_server)) == {admin["email"]}


def test_deleted_user_gets_no_email(
        app, mail_server, admin, second_admin, editor, dataset):
    helpers.call_action("user_delete", id=second_admin["id"])

    request_review(app, editor, dataset)

    assert set(received(mail_server)) == {admin["email"]}


def test_deleted_user_is_not_an_admin(second_admin, org):
    """Also when the membership itself was not removed."""
    import ckan.model as model
    from ckanext.approvalworkflow.helpers import get_org_admins_raw

    model.User.get(second_admin["id"]).state = "deleted"
    model.repo.commit()

    assert second_admin["id"] not in [
        user.id for user in get_org_admins_raw(org["id"])]


@keep_session
def test_warning_when_all_admins_are_removed(
        app, mail_server, admin, second_admin, editor, org, dataset):
    for user in (admin, second_admin):
        remove_member(org, user)

    page = request_review(app, editor, dataset)

    assert received(mail_server) == {}
    assert NO_ADMINS in page.text
