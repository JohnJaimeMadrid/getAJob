import json

from behave import given, then, when
from playwright.sync_api import expect

JOB_ID = "test-job-abc"

FIVE_MATCHES = {
    "status": "done",
    "result": {
        "profile": {
            "inferred_seniority": "mid",
            "occupation_labels": ["Software Developer"],
        },
        "top_skills": ["Python", "FastAPI", "PostgreSQL"],
        "matches": [
            {
                "rank": i,
                "score": round(0.9 - i * 0.05, 2),
                "matched_skills": ["Python"],
                "listing": {
                    "url": f"https://example.com/job/{i}",
                    "title": f"Developer Role {i}",
                    "company": "Acme Corp",
                    "source": "remoteok",
                },
            }
            for i in range(1, 6)
        ],
    },
}

NO_MATCHES = {
    "status": "done",
    "result": {
        "profile": {"inferred_seniority": "junior", "occupation_labels": []},
        "top_skills": [],
        "matches": [],
    },
}


def _route_api(page, match_status=200, results_body=None):
    if match_status >= 400:
        match_body = {"detail": "Unsupported file type"}
    else:
        match_body = {"job_id": JOB_ID, "status": "queued"}

    page.route(
        "**/match",
        lambda route: route.fulfill(
            status=match_status,
            content_type="application/json",
            body=json.dumps(match_body),
        ),
    )

    if results_body is not None:
        page.route(
            f"**/results/{JOB_ID}",
            lambda route: route.fulfill(
                content_type="application/json",
                body=json.dumps(results_body),
            ),
        )


def _upload_cv(page):
    page.set_input_files(
        "#cv-file",
        {"name": "cv.txt", "mimeType": "text/plain", "buffer": b"Python developer"},
    )
    page.click("#submit-btn")


@given("the upload page is open")
def step_open(context):
    context.page.goto(context.base_url)


@when("the user uploads a CV that produces five matches")
def step_upload_five(context):
    _route_api(context.page, results_body=FIVE_MATCHES)
    _upload_cv(context.page)


@when("the user uploads a CV that produces no matches")
def step_no_matches(context):
    _route_api(context.page, results_body=NO_MATCHES)
    _upload_cv(context.page)


@then("the no matches card is displayed")
def step_no_matches_card(context):
    expect(context.page.locator(".no-results")).to_be_visible(timeout=10_000)


@when("the user uploads a rejected file")
def step_upload_rejected(context):
    _route_api(context.page, match_status=400)
    _upload_cv(context.page)


@then("the page allows for a retry in the upload")
def step_retry_allowed(context):
    expect(context.page.locator("#submit-btn")).to_be_enabled(timeout=10_000)


@then("five match cards are displayed")
def step_five_cards(context):
    expect(context.page.locator(".match-card")).to_have_count(5, timeout=10_000)
