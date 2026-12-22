"""The web UI end to end: sign-in, roles, streamed answers, the case workflow, admin, Arabic."""

import re

from playwright.sync_api import expect

from .conftest import ADMIN, sign_in


def test_admin_signs_in_and_sees_every_screen(server, new_page):
    page = new_page()
    sign_in(page, server)
    expect(page).to_have_url(re.compile(r"/app/ask$"))
    nav = page.get_by_role("navigation", name="Main")
    for label in ("Ask", "Cases", "Review", "Simulator", "Users and roles"):
        expect(nav.get_by_role("link", name=label)).to_be_visible()


def test_sign_in_page_without_entra_offers_only_local_sign_in(server, new_page):
    page = new_page()
    page.goto(f"{server}/app/")
    expect(page.get_by_text("Sign-in with Microsoft Entra ID is not configured")).to_be_visible()
    expect(page.get_by_role("heading", name="Local development")).to_be_visible()


def test_external_id_offers_sign_in_and_create_account(entra_server, new_page):
    page = new_page()
    page.goto(f"{entra_server}/app/")
    expect(page.get_by_role("button", name="Sign in", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Create account")).to_be_visible()
    expect(page.get_by_text("Your password is never shared with this app.")).to_be_visible()


def test_a_work_tenant_offers_sign_in_only(work_server, new_page):
    page = new_page()
    page.goto(f"{work_server}/app/")
    expect(page.get_by_role("button", name="Sign in", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Create account")).to_have_count(0)


def test_the_usage_meter_counts_tokens_spent_on_an_answer(server, new_page):
    page = new_page()
    sign_in(page, server, "meter@example.com")  # self-registered locally: needs a role to ask
    admin = new_page()
    sign_in(admin, server)
    admin.goto(f"{server}/app/users")
    admin.get_by_role("row", name=re.compile("meter@example.com")).get_by_role("button", name="Edit").click()
    admin.get_by_role("checkbox", name=re.compile("^QA officer")).click()
    admin.get_by_role("button", name="Save").click()
    expect(admin.get_by_role("dialog")).to_have_count(0)
    page.reload()
    meter = page.get_by_role("meter", name="Tokens today")
    expect(meter).to_have_attribute("aria-valuenow", "0")
    page.fill("#ask-input", "What temperature must chilled yogurt stay at in the UAE?")
    page.keyboard.press("Enter")
    expect(page.locator("article").first.get_by_text("Answered")).to_be_visible()
    expect(meter).not_to_have_attribute("aria-valuenow", "0")
    expect(page.get_by_test_id("usage-meter")).to_contain_text("of 250,000")


def test_a_used_up_allowance_says_when_it_resets(limited_server, new_page):
    page = new_page()
    sign_in(page, limited_server)
    page.fill("#ask-input", "What temperature must chilled yogurt stay at in the UAE?")
    page.keyboard.press("Enter")
    expect(page.locator("article").first.get_by_text("Answered")).to_be_visible()  # under the limit
    page.fill("#ask-input", "And in Qatar?")
    page.keyboard.press("Enter")
    expect(
        page.get_by_text(re.compile(r"You have used your daily token allowance\. It resets"))
    ).to_be_visible()


def test_an_admin_sets_a_users_daily_limit(server, new_page):
    page = new_page()
    sign_in(page, server)
    page.goto(f"{server}/app/users")
    page.get_by_role("button", name="Invite user").click()
    page.fill("#inv-email", "limited@example.com")
    page.get_by_role("dialog").get_by_role("button", name="Invite", exact=True).click()
    row = page.get_by_role("row", name=re.compile("limited@example.com"))
    expect(row).to_contain_text("0 of 250,000")
    row.get_by_role("button", name="Edit").click()
    expect(page.locator("#limit-daily")).to_have_attribute("placeholder", "Default (250,000)")
    page.fill("#limit-daily", "1,000")
    page.get_by_role("button", name="Save").click()
    expect(row).to_contain_text("0 of 1,000")


def test_answer_streams_with_numbered_citations_and_sources(server, new_page):
    page = new_page()
    sign_in(page, server)
    page.fill("#ask-input", "What documents are needed to import chilled dairy into Saudi Arabia?")
    page.keyboard.press("Enter")
    answer = page.locator("article").first
    expect(answer.get_by_text("Answered")).to_be_visible()
    expect(answer.locator("button.font-mono").first).to_have_text("1")
    sources = page.get_by_role("complementary", name="Sources")
    expect(sources.get_by_text("Cited in the answer")).to_be_visible()
    expect(sources.get_by_text(re.compile(r"SA-PROFILE:"))).not_to_have_count(0)


def test_new_user_waits_for_a_role_then_sees_only_what_it_allows(server, new_page):
    user = new_page()
    sign_in(user, server, "importer@example.com")
    expect(user.get_by_role("heading", name="Your account has no role yet")).to_be_visible()

    admin = new_page()
    sign_in(admin, server)
    admin.get_by_role("link", name="Users and roles").click()
    row = admin.get_by_role("row", name=re.compile("importer@example.com"))
    row.get_by_role("button", name="Edit").click()
    admin.get_by_role("dialog").get_by_text("Importer", exact=True).click()
    admin.get_by_role("button", name="Save").click()
    expect(row.get_by_text("Importer", exact=True)).to_be_visible()

    user.reload()
    nav = user.get_by_role("navigation", name="Main")
    expect(nav.get_by_role("link", name="Ask")).to_be_visible()
    expect(nav.get_by_role("link", name="Cases")).to_be_visible()
    expect(nav.get_by_role("link", name="Users and roles")).to_have_count(0)
    expect(nav.get_by_role("link", name="Simulator")).to_have_count(0)
    user.goto(f"{server}/app/users")
    expect(user.get_by_role("heading", name="You don't have access to this page.")).to_be_visible()


def test_configured_admin_cannot_be_demoted_in_the_ui(server, new_page):
    page = new_page()
    sign_in(page, server)
    page.goto(f"{server}/app/users")
    row = page.get_by_role("row", name=re.compile(ADMIN))
    row.get_by_role("button", name="Edit").click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_text("Admin set in server configuration")).to_be_visible()
    expect(dialog.get_by_role("checkbox").first).to_be_disabled()


def test_case_from_simulated_evidence_through_approval_with_separation_of_duties(server, new_page):
    page = new_page()
    sign_in(page, server)
    page.goto(f"{server}/app/cases/new")
    page.get_by_role("button", name="Fill from simulator").click()
    expect(page.locator("textarea")).to_have_count(3)  # logger, manifest, a certificate at least
    page.get_by_role("button", name="Open case").click()
    expect(page).to_have_url(re.compile(r"/app/cases/[0-9a-f-]{36}$"))
    pending = page.locator("section[aria-labelledby=pending-title]")
    expect(pending.get_by_text("Approve the outcome")).to_be_visible()
    expect(page.get_by_role("heading", name="Assessment")).to_be_visible()
    pending.get_by_role("button", name="Submit").click()
    # a hold needs a second sign-off, and the approver may not give it
    expect(
        page.get_by_text("You approved this case, so a different person must give the second sign-off.")
    ).to_be_visible()


def test_simulator_draws_the_temperature_log(server, new_page):
    page = new_page()
    sign_in(page, server)
    page.goto(f"{server}/app/simulator")
    page.get_by_role("button", name="Run").click()
    expect(page.get_by_role("img", name=re.compile("Temperature log"))).to_be_visible()
    expect(page.get_by_role("heading", name="Findings")).to_be_visible()


def test_arabic_switches_the_whole_layout_to_right_to_left(server, new_page):
    page = new_page(lang="ar")
    page.goto(f"{server}/app/")
    page.fill("#dev-email", ADMIN)
    page.get_by_role("button", name="متابعة").click()
    expect(page.locator("html")).to_have_attribute("dir", "rtl")
    expect(page.get_by_role("navigation", name="Main").get_by_role("link", name="اسأل")).to_be_visible()


def test_phone_layout_uses_the_menu_drawer(server, new_page):
    page = new_page(width=390)
    sign_in(page, server)
    page.get_by_role("button", name="Menu").click()
    expect(page.get_by_role("dialog").get_by_role("link", name="Cases")).to_be_visible()
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= 390  # nothing scrolls sideways
