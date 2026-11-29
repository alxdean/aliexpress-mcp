"""Network-free system-browser lifecycle contract; never starts a browser."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import playwright.sync_api

from aliexpress_mcp import browser


@pytest.fixture
def runtime(monkeypatch):
    monkeypatch.setattr(browser, "_state", {})
    monkeypatch.setattr(browser, "_shutting_down", __import__("threading").Event())
    for name in ("AE_CHROME_BINARY", "AE_CHROME_SANDBOX", "AE_PROXY_SERVER"):
        monkeypatch.delenv(name, raising=False)
    # Legacy startup must fail without launching any process during RED.
    if hasattr(browser, "subprocess"):
        monkeypatch.setattr(browser.subprocess, "Popen", Mock(side_effect=AssertionError("external service forbidden")))
    chromium = Mock()
    pw = SimpleNamespace(chromium=chromium, stop=Mock())
    monkeypatch.setattr(playwright.sync_api, "sync_playwright", lambda: SimpleNamespace(start=lambda: pw))
    import shutil
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/chromium")
    return pw, chromium


@pytest.mark.parametrize("setting", ["false", "0", "no"])
def test_sandbox_opt_out_is_explicit(runtime, monkeypatch, setting):
    monkeypatch.setenv("AE_CHROME_SANDBOX", setting)
    browser._start()
    assert runtime[1].launch.call_args.kwargs["chromium_sandbox"] is False


@pytest.mark.parametrize("setting", ["true", "1", "yes", "TRUE"])
def test_sandbox_remains_enabled(runtime, monkeypatch, setting):
    monkeypatch.setenv("AE_CHROME_SANDBOX", setting)
    browser._start()
    assert runtime[1].launch.call_args.kwargs["chromium_sandbox"] is True


def test_invalid_sandbox_configuration_fails_closed(runtime, monkeypatch):
    monkeypatch.setenv("AE_CHROME_SANDBOX", "typo")
    with pytest.raises(browser.BrowserUnavailable, match="AE_CHROME_SANDBOX"):
        browser._start()
    runtime[1].launch.assert_not_called()


def test_optional_proxy_is_passed_to_launch(runtime, monkeypatch):
    monkeypatch.setenv("AE_PROXY_SERVER", "http://egress-proxy:3128")
    browser._start()
    assert runtime[1].launch.call_args.kwargs["proxy"] == {"server": "http://egress-proxy:3128"}


def test_launches_configured_system_browser_without_cdp(runtime, monkeypatch):
    pw, chromium = runtime
    monkeypatch.setenv("AE_CHROME_BINARY", "/usr/bin/chromium")
    monkeypatch.setenv("SECRET_TOKEN", "must-not-leak")
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.setenv("HOME", "/isolated/home")
    result = browser._start()
    assert result == (pw, chromium.launch.return_value)
    kwargs = chromium.launch.call_args.kwargs
    assert kwargs["executable_path"] == "/usr/bin/chromium"
    assert kwargs["headless"] is True
    assert kwargs["chromium_sandbox"] is True
    assert kwargs["env"]["PATH"] == "/usr/bin"
    assert kwargs["env"]["HOME"] == "/isolated/home"
    assert set(kwargs["env"]) <= {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "DISPLAY", "XDG_RUNTIME_DIR", "SYSTEMROOT"}
    assert "proxy" not in kwargs
    assert "--no-sandbox" not in kwargs.get("args", [])
    chromium.connect_over_cdp.assert_not_called()
    chromium.launch_persistent_context.assert_not_called()


@pytest.mark.parametrize("candidate", ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable"])
def test_discovers_installed_browser(runtime, monkeypatch, candidate):
    import shutil
    monkeypatch.setattr(shutil, "which", lambda name: "/system/" + name if name == candidate else None)
    browser._start()
    assert runtime[1].launch.call_args.kwargs["executable_path"] == "/system/" + candidate


@pytest.mark.parametrize("configured", [None, "/missing/chrome"])
def test_missing_browser_is_actionable_without_playwright_download(runtime, monkeypatch, configured):
    import shutil
    monkeypatch.setattr(shutil, "which", lambda name: None)
    if configured:
        monkeypatch.setenv("AE_CHROME_BINARY", configured)
    with pytest.raises(browser.BrowserUnavailable, match="Install.*Chrome/Chromium.*AE_CHROME_BINARY"):
        browser._start()
    runtime[1].launch.assert_not_called()
    runtime[1].connect_over_cdp.assert_not_called()


def test_reuses_connected_browser_without_external_service(runtime):
    instance = runtime[1].launch.return_value
    instance.is_connected.return_value = True
    assert browser._ensure() is instance
    assert browser._ensure() is instance
    runtime[1].launch.assert_called_once()


def test_shutdown_closes_objects_on_the_owner_thread(runtime, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    events = []
    with ThreadPoolExecutor(max_workers=1) as executor:
        monkeypatch.setattr(browser, "_executor", executor)
        owner = executor.submit(threading.get_ident).result()
        browser._state.update(browser=SimpleNamespace(close=lambda: events.append(("close", threading.get_ident()))),
                              pw=SimpleNamespace(stop=lambda: events.append(("stop", threading.get_ident()))))
        browser.shutdown()
        assert events == [("close", owner), ("stop", owner)]
        assert browser._state == {}
        assert browser._shutting_down.is_set()
        with pytest.raises(browser.BrowserUnavailable, match="shutting down"):
            executor.submit(browser._ensure).result()
        browser.shutdown()
        assert len(events) == 2


def test_search_context_closes_when_page_creation_fails(runtime, monkeypatch):
    ctx = Mock()
    ctx.new_page.side_effect = RuntimeError("page creation failed")
    monkeypatch.setattr(browser, "_ensure", lambda: object())
    monkeypatch.setattr(browser, "_context", lambda _: ctx)
    with pytest.raises(RuntimeError, match="page creation"):
        browser._fetch_search("https://example.test/")
    ctx.close.assert_called_once()


def test_context_initialization_failure_closes_ephemeral_context(runtime):
    instance = runtime[1].launch.return_value
    ctx = instance.new_context.return_value
    ctx.add_cookies.side_effect = RuntimeError("cookie initialization failed")
    with pytest.raises(RuntimeError, match="cookie initialization"):
        browser._context(instance)
    ctx.close.assert_called_once()


def test_contexts_are_fresh_and_never_persistent(runtime):
    instance = runtime[1].launch.return_value
    contexts = [Mock(), Mock()]
    instance.new_context.side_effect = contexts
    assert browser._context(instance) is contexts[0]
    assert browser._context(instance) is contexts[1]
    for call in instance.new_context.call_args_list:
        assert "user_data_dir" not in call.kwargs
        assert "storage_state" not in call.kwargs
    runtime[1].launch_persistent_context.assert_not_called()


def test_failed_launch_stops_playwright_without_leaking_error_details(runtime):
    runtime[1].launch.side_effect = RuntimeError("secret token from provider")
    with pytest.raises(browser.BrowserUnavailable, match=r"startup failed \(RuntimeError\)") as exc:
        browser._start()
    assert "secret" not in str(exc.value)
    runtime[0].stop.assert_called_once()


def test_teardown_stops_playwright_even_when_browser_close_fails(runtime):
    instance = runtime[1].launch.return_value
    instance.close.side_effect = RuntimeError("already gone")
    browser._state.update(browser=instance, pw=runtime[0])
    browser._teardown()
    runtime[0].stop.assert_called_once()
    assert browser._state == {}


def test_dockerfile_uses_only_system_chromium():
    from pathlib import Path
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()
    assert [line for line in dockerfile.splitlines() if line.startswith("FROM ")] == ["FROM python:3.13-slim-trixie"]
    assert "chromium" in dockerfile
    assert "--uid 10001" in dockerfile
    assert "USER mcp" in dockerfile
    for forbidden in ("obscura", "sha256sum", "curl --", "playwright install", "--no-sandbox", "AE_CHROME_SANDBOX=false"):
        assert forbidden not in dockerfile.lower()
