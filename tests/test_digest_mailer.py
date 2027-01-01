"""Unit tests for jobhunt.digest HTML generation and jobhunt.mailer SMTP message handling."""

from __future__ import annotations

import smtplib
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from jobhunt import digest, mailer
from jobhunt.fetch import Job


def test_badge_color_levels():
    j1 = Job("1", "gh", "Acme", "Dev", "Remote", "http://x", "desc", score=9.2)
    j2 = Job("2", "gh", "Acme", "Dev", "Remote", "http://x", "desc", score=7.5)
    j3 = Job("3", "gh", "Acme", "Dev", "Remote", "http://x", "desc", score=5.0)
    assert "#15803d" in digest._badge(j1)
    assert "#b45309" in digest._badge(j2)
    assert "#475569" in digest._badge(j3)


def test_digest_helpers_empty_branches():
    assert digest._bullets([]) == ""
    assert digest._section("Label", "") == ""
    assert digest._para("") == ""


def test_digest_build_escapes_xss():
    xss_job = Job(
        job_id="greenhouse:acme:1",
        ats="greenhouse",
        company="<script>alert('company')</script>",
        title="Backend Engineer <img src=x onerror=alert(1)>",
        location="Bangalore & Remote",
        url="https://example.com/job?a=1&b=2",
        description="description",
        score=9.2,
        reason="Good fit <script>",
        draft={
            "fit_summary": "Clean summary",
            "tailored_bullets": ["Bullet 1 <xss>"],
            "gaps": ["Gap 1"],
            "cover_note": "Cover note text",
            "questions_to_ask": ["Question 1?"],
        },
    )

    subject, html_doc = digest.build([xss_job], scanned=10, candidates=5, stats={"tracked": 1, "applied": 0})
    assert "<script>" not in html_doc
    assert "&lt;script&gt;" in html_doc
    assert "Remote Role" in subject


def test_digest_card_with_none_draft():
    job = Job("1", "gh", "Acme", "Dev", "Remote", "http://x", "desc")
    job.draft = None  # type: ignore[assignment]
    subject, html_doc = digest.build([job], 1, 1, {})
    assert "Dev" in html_doc


def test_digest_build_empty_list():
    subject, html_doc = digest.build([], scanned=50, candidates=0, stats={"tracked": 5, "applied": 1})
    assert "No new job matches today" in subject
    assert "0 candidates cleared" in html_doc


def test_mailer_send(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SMTP_USER", "user@example.com")
    monkeypatch.setenv("SMTP_PASS", "app_password_secret")
    monkeypatch.setenv("MAIL_TO", "recipient@example.com")

    with patch("smtplib.SMTP") as mock_smtp_cls:
        mock_smtp_inst = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_smtp_inst

        mailer.send("Test Digest Subject", "<p>Digest body</p>")

        mock_smtp_inst.starttls.assert_called_once()
        mock_smtp_inst.login.assert_called_once_with("user@example.com", "app_password_secret")
        mock_smtp_inst.send_message.assert_called_once()
        sent_msg = mock_smtp_inst.send_message.call_args[0][0]
        assert sent_msg["Subject"] == "Test Digest Subject"
        assert sent_msg["To"] == "recipient@example.com"


def test_mailer_missing_smtp_user(monkeypatch: pytest.MonkeyPatch):
    """SMTP_USER is accessed via os.environ[] — missing key raises KeyError."""
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.setenv("SMTP_PASS", "password")
    with pytest.raises(KeyError):
        mailer.send("Subject", "<p>body</p>")


def test_mailer_smtp_auth_failure(monkeypatch: pytest.MonkeyPatch):
    """SMTPAuthenticationError is re-raised after printing a diagnostic."""
    import smtplib

    monkeypatch.setenv("SMTP_USER", "user@example.com")
    monkeypatch.setenv("SMTP_PASS", "wrong_password")

    with patch("smtplib.SMTP") as mock_smtp_cls:
        mock_smtp_inst = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_smtp_inst
        mock_smtp_inst.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Auth failed")

        with pytest.raises(smtplib.SMTPAuthenticationError):
            mailer.send("Subject", "<p>body</p>")


def test_mailer_generic_exception(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SMTP_USER", "user@example.com")
    monkeypatch.setenv("SMTP_PASS", "password")

    with patch("smtplib.SMTP") as mock_smtp_cls:
        mock_smtp_cls.side_effect = RuntimeError("SMTP server down")
        with pytest.raises(RuntimeError, match="SMTP server down"):
            mailer.send("Subject", "<p>body</p>")


def test_digest_card_with_outreach_and_cover():
    job = Job(
        job_id="ashby:openai:1",
        ats="ashby",
        company="OpenAI",
        title="AI Engineer",
        location="Remote",
        url="https://jobs.ashbyhq.com/openai/1",
        description="Build LLM applications",
        score=8.5,
        reason="Direct stack fit",
        draft={
            "fit_summary": "Strong fit for Python and LLMs.",
            "india_eligibility": "Verified India-Friendly",
            "best_project": "Edvanta AI",
            "tailored_bullets": ["Engineered Flask backend."],
            "matching_skills": ["Python", "Flask", "Gemini API"],
            "gaps": ["None"],
            "cover_note": "Dear OpenAI team,\nI am writing to apply...",
            "cold_outreach": "Hi! I built Edvanta...",
            "questions_to_ask": ["What is the primary LLM infrastructure?"],
        },
    )
    card_html = digest._card(job)
    assert "Why It Fits" in card_html
    assert "Verified India-Friendly" in card_html
    assert "OpenAI" in card_html


def test_digest_write(tmp_path: Path):
    target = tmp_path / "out" / "custom_digest.html"
    res = digest.write("<html><body>Digest</body></html>", target)
    assert res.exists()
    assert "Digest" in res.read_text(encoding="utf-8")


def test_digest_build_with_custom_profile():
    job = Job("1", "gh", "Acme", "Dev", "Remote", "http://x", "desc", score=8.5)
    custom_profile = {"name": "Jane Doe", "education": "M.S. Computer Science, Stanford 2025"}
    subject, html_doc = digest.build([job], 10, 5, {"tracked": 10}, profile=custom_profile)
    assert "Matched for Jane Doe" in subject
    assert "Jane Doe" in html_doc
    assert "Stanford 2025" in html_doc


def test_digest_responsive_structure():
    job = Job(
        "greenhouse:stripe:1",
        "greenhouse",
        "Stripe",
        "Senior Backend Engineer",
        "Remote",
        "https://stripe.com/job/1",
        "desc",
        score=9.5,
        draft={
            "fit_summary": "Top match",
            "india_eligibility": "Verified India-Friendly",
            "best_project": "Payments Engine",
            "tailored_bullets": ["Built real-time payout pipeline."],
            "cold_outreach": "Hey team, check out my payment engine repo.",
            "cover_note": "I'd love to join Stripe.",
        },
    )
    subject, html_doc = digest.build([job], 20, 5, {"tracked": 20})
    assert "viewport" in html_doc
    assert "@media" in html_doc
    assert "box-sizing:border-box" in html_doc
    assert "overflow-wrap:anywhere" in html_doc or "word-break:break-word" in html_doc
    assert "digest-card" in html_doc
    # Ensure body does not have display:flex (which Gmail breaks into horizontal row)
    assert '<body style="margin:0;padding:16px 8px;background:' in html_doc
    assert "display:flex" not in html_doc.split("<body")[1].split('<div class="digest-wrap"')[0]


def test_digest_logo_and_source_footer_with_jobs(monkeypatch: pytest.MonkeyPatch):
    """Verify brand logo and source link footer follow APP_BASE_URL dynamically."""
    monkeypatch.setenv("APP_BASE_URL", "https://custom-radar.example.com")
    job = Job("1", "gh", "Acme", "Dev", "Remote", "http://x", "desc", score=8.5)
    subject, html_doc = digest.build([job], 10, 5, {"tracked": 10})
    assert "https://custom-radar.example.com/logo.png" in html_doc
    assert "https://custom-radar.example.com" in html_doc
    assert 'class="digest-footer"' in html_doc
    assert "Source:" in html_doc


def test_digest_logo_in_empty_state(monkeypatch: pytest.MonkeyPatch):
    """Verify brand logo and source link footer render cleanly when no jobs matched."""
    monkeypatch.setenv("APP_BASE_URL", "https://custom-radar.example.com")
    subject, html_doc = digest.build([], 10, 0, {"tracked": 10})
    assert "https://custom-radar.example.com/logo.png" in html_doc
    assert "https://custom-radar.example.com" in html_doc
    assert "Daily Radar Scan Completed" in html_doc
    assert 'class="digest-footer"' in html_doc


def test_mailer_empty_credentials_raises():
    """Verify mailer.send raises ValueError when SMTP_USER or SMTP_PASS is empty."""
    with patch.dict("os.environ", {"SMTP_USER": "", "SMTP_PASS": ""}):
        with pytest.raises(ValueError, match="must not be empty"):
            mailer.send("Subject", "<p>Body</p>", to_email="test@example.com")


def test_digest_flexbox_and_spacing_consistency():
    """Verify digest HTML elements enforce email client compatibility, standard table/block layouts, and spacing."""
    job = Job(
        job_id="ashby:stripe:1",
        ats="ashby",
        company="Stripe",
        title="Staff Infrastructure Engineer",
        location="Bengaluru, India / Remote",
        url="https://stripe.com/jobs/1",
        description="Build highly reliable payment infra",
        score=9.6,
        reason="Direct match for distributed systems experience",
        draft={
            "fit_summary": "Exceptional fit with candidate distributed systems background.",
            "india_eligibility": "India-Based Role",
            "best_project": "Global Ledger Core",
            "tailored_bullets": ["Architected distributed ledger pipeline.", "Optimized latency down to 12ms."],
            "matching_skills": ["Python", "Go", "Distributed Systems", "PostgreSQL"],
            "gaps": ["None identified"],
            "cold_outreach": "Hi hiring team, I developed Global Ledger Core...",
            "cover_note": "Dear Stripe Team,\nI am thrilled to apply...",
            "questions_to_ask": ["How is consensus managed across geographic regions?"],
            "salary_range_inr": "₹45,00,000 - ₹65,00,000",
        },
    )
    subject, html_doc = digest.build([job], scanned=88, candidates=12, stats={"tracked": 88})

    # Validate card container and block layout (preventing Gmail mobile multi-column collapse)
    assert 'class="digest-card"' in html_doc
    assert "display:block" in html_doc
    assert "display:flex" not in html_doc.split('<div class="digest-wrap"')[1].split('<table')[0]

    # Validate rich sections and badges
    assert "India-Based Role" in html_doc
    assert "Project: Global Ledger Core" in html_doc
    assert "₹45,00,000 - ₹65,00,000" in html_doc
    assert "Tailored Highlights" in html_doc
    assert "Key Matching Skills" in html_doc
    assert "Gaps &amp; Hard Requirements" in html_doc or "Gaps & Hard Requirements" in html_doc
    assert "Direct Outreach Note" in html_doc
    assert "Cover Note (Edit Before Sending)" in html_doc
    assert "Technical Questions to Ask" in html_doc

    # Validate footer and media queries
    assert "border-top:1px solid #e2e8f0" in html_doc
    assert "@media only screen and (max-width: 480px)" in html_doc
    assert "@media only screen and (max-width: 340px)" in html_doc


def test_smtp_session_reuse(monkeypatch: pytest.MonkeyPatch):
    """Verify SMTPSession maintains a single persistent connection across multiple dispatches."""
    mailer.reset_sent_count()
    monkeypatch.setenv("SMTP_USER", "user@example.com")
    monkeypatch.setenv("SMTP_PASS", "app_password_secret")

    with patch("smtplib.SMTP") as mock_smtp_cls:
        mock_server = MagicMock()
        mock_server.noop.return_value = (250, b"OK")
        mock_smtp_cls.return_value = mock_server

        with mailer.SMTPSession() as session:
            mailer.send("Subject 1", "<p>Digest 1</p>", to_email="user1@domain.com", session=session)
            mailer.send("Subject 2", "<p>Digest 2</p>", to_email="user2@domain.com", session=session)

        # Connection should only be initiated once
        assert mock_smtp_cls.call_count == 1
        assert mock_server.starttls.call_count == 1
        assert mock_server.login.call_count == 1
        assert mock_server.send_message.call_count == 2
        mock_server.quit.assert_called_once()
    mailer.reset_sent_count()


def test_mailer_circuit_breaker_max_daily_send(monkeypatch: pytest.MonkeyPatch):
    """Verify circuit breaker prevents sending more than MAX_DAILY_SEND emails."""
    mailer.reset_sent_count()
    monkeypatch.setenv("SMTP_USER", "user@example.com")
    monkeypatch.setenv("SMTP_PASS", "app_password_secret")

    # Artificially set sent counter to MAX_DAILY_SEND
    monkeypatch.setattr(mailer, "_sent_counter", mailer.MAX_DAILY_SEND)

    with patch("smtplib.SMTP") as mock_smtp_cls:
        mailer.send("Subject", "<p>Body</p>", to_email="candidate@domain.com")
        # Should not attempt SMTP connection or dispatch
        assert mock_smtp_cls.call_count == 0

    mailer.reset_sent_count()


def test_mailer_get_sent_count():
    """Verify get_sent_count reflects dispatched message counter accurately."""
    mailer.reset_sent_count()
    assert mailer.get_sent_count() == 0
    mailer._sent_counter = 5
    assert mailer.get_sent_count() == 5
    mailer.reset_sent_count()
    assert mailer.get_sent_count() == 0


def test_build_message_fallback_for_empty_plain_text():
    """Verify build_message provides a fallback plain-text summary when HTML contains only tags."""
    msg = mailer.build_message("Test Subject", "<p></p><div></div>", "to@test.com", "from@test.com")
    content = msg.get_body(preferencelist=("plain",)).get_content()
    assert "Job Hunter Executive Digest" in content


def test_smtp_session_noop_reuse_and_disconnect_reconnect(monkeypatch: pytest.MonkeyPatch):
    """Verify SMTPSession reuses connection when noop succeeds and reconnects on disconnect."""
    monkeypatch.setenv("SMTP_USER", "user@test.com")
    monkeypatch.setenv("SMTP_PASS", "pass123")

    mock_server = MagicMock()
    mock_server.noop.return_value = (250, b"OK")

    with patch("smtplib.SMTP", return_value=mock_server):
        session = mailer.SMTPSession()
        session.connect()
        # Second connect should reuse because noop == 250
        session.connect()
        assert session.server is mock_server

        # Test reconnect on SMTPServerDisconnected
        mock_server.send_message.side_effect = [smtplib.SMTPServerDisconnected("Lost connection"), None]
        msg = mailer.build_message("Subj", "Body", "to@test.com", "from@test.com")
        session.send_message(msg)
        assert mock_server.send_message.call_count == 2
        session.close()


def test_smtp_session_quit_exception_handled():
    """Verify quit exception on close does not crash the session teardown."""
    session = mailer.SMTPSession(user="u", password="p")
    mock_server = MagicMock()
    mock_server.quit.side_effect = Exception("Socket closed unexpectedly")
    session.server = mock_server
    session.close()
    assert session.server is None


def test_build_message_strips_crlf_header_injection():
    """Verify Subject, To, and From strip CR/LF so extra headers like Bcc cannot be injected."""
    msg = mailer.build_message(
        subject="Daily Matches\r\nBcc: attacker@evil.com",
        html_body="<p>Hello</p>",
        to_addr="user@test.com\nCc: leak@evil.com",
        from_addr="sender@test.com\rX-Evil: 1",
    )
    assert "\r" not in msg["Subject"]
    assert "\n" not in msg["Subject"]
    assert "\r" not in msg["Subject"]
    assert "\n" not in msg["Subject"]
    assert "\r" not in msg["To"]
    assert "\n" not in msg["To"]
    assert "\r" not in msg["From"]
    assert "\n" not in msg["From"]
    assert "Bcc" not in msg
    assert "Cc" not in msg
    assert "X-Evil" not in msg
    assert msg["Subject"].startswith("Daily Matches")


def test_digest_never_infers_name_from_email():
    """Privacy invariant: an email-only profile must keep generic Candidate greeting."""
    subject, html = digest.build(
        [], scanned=5, candidates=0, stats={"tracked": 5}, profile={"email": "tanish.jain@example.com"}
    )
    assert "Tanish" not in subject
    assert "Tanish" not in html
    assert "Candidate" in html




