"""Coverage and edge-case tests for redoubt/ui.py (real widgets driven headless)."""

import asyncio
import contextlib
from datetime import datetime
from types import SimpleNamespace

import pytest
from rich.text import Text
from textual.widgets import (
    Button,
    Input,
    Label,
    ListView,
    OptionList,
    RichLog,
    Static,
    Switch,
)

from redoubt import contact_validation as cv
from redoubt import (
    crypto,
    onion,
    ui,
    update_check,
)
from redoubt import identity as idmod
from redoubt import onion_service as osvc
from redoubt import protocol as proto
from redoubt import storage as st

ADDR = onion.address_from_seed(bytes(range(32)))


class FakeNet:
    on_message = on_status = on_ack = on_statusbar_message = None

    def __init__(self):
        self.sent = []
        self.dropped = []

    def drop_contact(self, cid):
        self.dropped.append(cid)

    def send_text(self, contact_id, text, msg_id=None):
        self.sent.append((contact_id, text, msg_id))
        return msg_id


class FakeOnion:
    """OnionService stand-in with a scripted outcome for enable()"""

    def __init__(self, outcome=osvc.READY, address=None, message=""):
        self.state, self.message, self.address, self.outcome = (
            osvc.OFF,
            message,
            address,
            outcome,
        )
        self.enabled = self.disabled = 0
        self.tor = None

    busy = property(lambda s: s.state in osvc.BUSY_STATES)
    status_text = property(
        lambda s: {
            "off": "Off",
            "ready": "Online: onion service published",
            "need_install": "Tor is not installed",
        }.get(s.state, s.state)
    )

    def enable(self):
        self.enabled += 1
        self.state = self.outcome
        if self.outcome == osvc.READY:
            self.address = ADDR
        return self.outcome == osvc.READY

    def disable(self):
        self.disabled += 1
        self.state = osvc.OFF

    def regenerate_key(self):
        self.address = "regenerated.onion"
        return self.address


@pytest.fixture(autouse=True)
def clean_settings():
    ui.save_settings({})
    yield
    ui.save_settings({})


@pytest.fixture
def env(tmp_path, vault_key):
    ident = idmod.Identity(crypto.generate_x25519_keypair(), vault_key)
    store = st.Storage(vault_key, str(tmp_path / "ui.db"))
    yield ident, store
    store.close()
    ident.wipe()


def run(coro):
    return asyncio.run(coro)


def card():
    raw = crypto.public_key_to_raw(crypto.generate_x25519_keypair().public_key())
    return proto.b64(raw), crypto.fingerprint_of(raw)


async def settle(pilot, n=6):
    for _ in range(n):
        await pilot.pause(0.05)


def _make_app(ident, store, net=None, onion=None):
    return ui.RedoubtApp(ident, store, net or FakeNet(), onion)


## ---------------------------------------------------------------- settings / ContactItem


def test_save_settings_ignores_chmod_and_cleanup_failures(monkeypatch, tmp_path):
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(ui, "SETTINGS_FILE", str(settings))
    monkeypatch.setattr(
        ui.os, "chmod", lambda path, mode: (_ for _ in ()).throw(OSError("no chmod"))
    )
    ui.save_settings({"a": 1})
    assert ui.load_settings() == {"a": 1}

    monkeypatch.setattr(
        ui.os, "remove", lambda path: (_ for _ in ()).throw(OSError("no remove"))
    )
    ui.save_settings(
        {"bad": object()}
    )  # json.dump fails, cleanup fails: must not raise
    assert ui.load_settings() == {"a": 1}


def test_contact_item_preview_truncation_escapes_markup(monkeypatch):
    monkeypatch.setattr(
        ui.ContactItem,
        "app",
        SimpleNamespace(current_theme=SimpleNamespace(success="green")),
        raising=False,
    )
    item = ui.ContactItem(
        "f" * 64, "Bob", preview="x" * 40, preview_time="12:00", unread_count=0
    )
    plain = Text.from_markup(item.format_label()).plain
    assert "x" * 17 + "..." in plain and "x" * 20 not in plain

    item = ui.ContactItem(
        "f" * 64, "Bob", preview="[red]hello", preview_time="12:00", unread_count=2
    )
    plain = Text.from_markup(item.format_label()).plain
    assert "[red]hello" in plain and "[ NEW ]" in plain


def test_contact_item_set_status_and_unread_update_the_label(env):
    ident, store = env
    pub, fp = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot, 6)
            item = app._items[fp]
            item.preview = "hi"
            item.preview_time = "12:00"
            item.set_status("online")
            item.set_unread_count(3)
            await settle(pilot, 2)
            text = str(item.query_one("#contact_text", Label).render())
            assert "●" in text and "Bob" in text and "(3)" in text
            assert item.unread_count == 3
            item.set_status("offline")
            item.set_unread_count(0)
            await settle(pilot, 2)
            text = str(item.query_one("#contact_text", Label).render())
            assert "○" in text and "(3)" not in text
            assert item.unread_count == 0

    run(go())


## ---------------------------------------------------------------- simple modals


@pytest.mark.parametrize(
    "screen_cls, expected",
    [
        (ui.ConfirmClearScreen, "clear all chat"),
        (ui.ConfirmQuitScreen, "quit Redoubt"),
    ],
)
def test_confirm_clear_and_quit_screens_yes_no(env, screen_cls, expected):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        results = []
        async with app.run_test(size=(120, 50)) as pilot:
            for button_id, value in (("yes", True), ("no", False)):
                app.push_screen(screen_cls(), results.append)
                await settle(pilot, 4)
                assert expected in str(app.screen.query_one(Label).render())
                app.screen.query_one(f"#{button_id}", Button).press()
                await settle(pilot, 4)
                assert results[-1] is value

    run(go())


def test_confirm_screen_yes_no_and_escape(env):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        results = []
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(ui.ConfirmScreen("[b]Proceed?[/]"), results.append)
            await settle(pilot, 4)
            assert "Proceed?" in str(app.screen.query_one(Label).render())
            app.screen.query_one("#yes", Button).press()
            await settle(pilot, 4)
            assert results[-1] is True
            app.push_screen(ui.ConfirmScreen("Delete?"), results.append)
            await settle(pilot, 4)
            app.screen.query_one("#no", Button).press()
            await settle(pilot, 4)
            assert results[-1] is False
            app.push_screen(ui.ConfirmScreen("Escape?"), results.append)
            await settle(pilot, 4)
            app.screen.action_no()
            await settle(pilot, 4)
            assert results[-1] is False

    run(go())


def test_menu_screen_options_click_outside_and_close(env):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        results = []
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(ui.MenuScreen(), results.append)
            await settle(pilot, 4)
            screen = app.screen
            assert screen.query_one("#main_menu", OptionList).has_focus
            event = SimpleNamespace(
                option=SimpleNamespace(id="settings"), stop=lambda: None
            )
            screen.on_option_list_option_selected(event)
            await settle(pilot, 4)
            assert results[-1] == "settings"

            app.push_screen(ui.MenuScreen(), results.append)
            await settle(pilot, 4)
            screen = app.screen
            screen.action_close()
            await settle(pilot, 4)
            assert results[-1] is None

            app.push_screen(ui.MenuScreen(), results.append)
            await settle(pilot, 4)
            screen = app.screen
            screen.get_widget_at = lambda x, y: (
                screen,
                None,
            )  # click outside the dropdown
            screen.on_click(SimpleNamespace(screen_x=1, screen_y=1))
            await settle(pilot, 4)
            assert results[-1] is None

            app.push_screen(ui.MenuScreen(), results.append)
            await settle(pilot, 4)
            screen = app.screen
            count_before = len(results)
            screen.get_widget_at = lambda x, y: (
                object(),
                None,
            )  # click on a child widget: keep menu open
            screen.on_click(SimpleNamespace(screen_x=1, screen_y=1))
            await settle(pilot, 2)
            assert (
                isinstance(app.screen, ui.MenuScreen) and len(results) == count_before
            )

    run(go())


@pytest.mark.parametrize(
    "screen_factory",
    [
        lambda ident: ui.AboutScreen(),
        lambda ident: ui.ShowCardScreen(ident),
        lambda ident: ui.ShowCardScreen(ident, onion_address=ADDR),
        lambda ident: ui.VersionNoticeScreen("1.0.0", "1.0.1", "update"),
        lambda ident: ui.VersionNoticeScreen("1.0.1", "1.0.0", "regression"),
    ],
)
def test_simple_modals_close_button_and_action(env, screen_factory):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        results = []
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(screen_factory(ident), results.append)
            await settle(pilot, 4)
            text = " ".join(str(w.render()) for w in app.screen.query(Label))
            assert text
            app.screen.query_one("#close", Button).press()
            await settle(pilot, 4)
            assert results[-1] is None

            app.push_screen(screen_factory(ident), results.append)
            await settle(pilot, 4)
            if hasattr(app.screen, "action_close"):
                app.screen.action_close()
            await settle(pilot, 4)
            assert results[-1] is None

    run(go())


def test_show_card_screen_without_onion_address_has_no_onion_label(env):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(ui.ShowCardScreen(ident))
            await settle(pilot, 4)
            assert len(app.screen.query("#card_onion")) == 0
            assert len(app.screen.query("#card_fingerprint")) == 1

    run(go())


def test_version_notice_screen_texts(env):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(ui.VersionNoticeScreen("1.2.3", "1.2.4", "update"))
            await settle(pilot, 4)
            text = str(app.screen.query_one(Label).render())
            assert "Update available" in text and update_check.RELEASES_URL in text
            app.screen.action_close()
            await settle(pilot, 4)

            app.push_screen(ui.VersionNoticeScreen("1.2.4", "1.2.3", "regression"))
            await settle(pilot, 4)
            text = str(app.screen.query_one(Label).render())
            assert "Possible regression" in text and "withdrawn" in text

    run(go())


def test_confirm_revoke_screen_escapes_name_and_supports_no(env):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        results = []
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(ui.ConfirmRevokeScreen("[red]Bob[/]"), results.append)
            await settle(pilot, 4)
            text = str(app.screen.query_one(Label).render())
            assert "[red]Bob[/]" in text
            app.screen.query_one("#no", Button).press()
            await settle(pilot, 4)
            assert results[-1] is False
            app.push_screen(ui.ConfirmRevokeScreen("Bob"), results.append)
            await settle(pilot, 4)
            app.screen.query_one("#yes", Button).press()
            await settle(pilot, 4)
            assert results[-1] is True

    run(go())


def test_confirm_dialogs_escape_cancels_without_destructive_action(env):
    ident, store = env
    pub, fp = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    store.store_message("m1", fp, "in", 1000, "keep me")

    async def go():
        app = _make_app(ident, store)
        results = []
        async with app.run_test(size=(120, 50)) as pilot:
            for screen_cls in (ui.ConfirmClearScreen, ui.ConfirmQuitScreen):
                app.push_screen(screen_cls(), results.append)
                await settle(pilot, 4)
                await pilot.press("escape")
                await settle(pilot, 4)
                assert results[-1] is False and not isinstance(app.screen, screen_cls)

            app.push_screen(ui.ConfirmRevokeScreen("Bob"), results.append)
            await settle(pilot, 4)
            await pilot.press("escape")
            await settle(pilot, 4)
            assert results[-1] is False and not isinstance(
                app.screen, ui.ConfirmRevokeScreen
            )
        assert store.get_contact(fp) is not None and store.get_history(fp)

    run(go())


## ---------------------------------------------------------------- ContactListScreen


def test_contact_list_empty_closes(env):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        results = []
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(ui.ContactListScreen([]), results.append)
            await settle(pilot, 4)
            assert "No saved contacts" in str(
                app.screen.query_one("#cl_empty", Label).render()
            )
            app.screen.on_button_pressed(
                SimpleNamespace(button=SimpleNamespace(id="unknown"), stop=lambda: None)
            )
            await settle(pilot, 2)
            assert isinstance(app.screen, ui.ContactListScreen) and results == []
            app.screen.query_one("#cl_close", Button).press()
            await settle(pilot, 4)
            assert results[-1] is None

            app.push_screen(ui.ContactListScreen([]), results.append)
            await settle(pilot, 4)
            app.screen.action_close()
            await settle(pilot, 4)
            assert results[-1] is None

    run(go())


def test_contact_list_revoke_confirm_removes_rows_and_shows_empty_label(env):
    ident, store = env
    pub1, fp1 = card()
    pub2, fp2 = card()
    store.add_contact(fp1, "Alice", "10.0.0.1", 60717, pub1)
    store.add_contact(fp2, "Bob", "10.0.0.2", 60717, pub2)
    net = FakeNet()

    async def go():
        app = _make_app(ident, store, net)
        results = []
        async with app.run_test(size=(140, 60)) as pilot:
            await settle(pilot, 4)
            app.push_screen(ui.ContactListScreen(store.list_contacts()), results.append)
            await settle(pilot, 4)
            screen = app.screen
            buttons = list(screen.query(ui.RevokeButton))
            assert len(buttons) == 2

            buttons[0].press()
            await settle(pilot, 4)
            assert isinstance(app.screen, ui.ConfirmRevokeScreen)
            app.screen.query_one("#no", Button).press()  # cancelled: nothing removed
            await settle(pilot, 4)
            assert (
                store.get_contact(fp1) is not None
                and len(list(app.screen.query(ui.RevokeButton))) == 2
            )

            buttons[0].press()
            await settle(pilot, 4)
            app.screen.query_one("#yes", Button).press()
            await settle(pilot, 6)
            assert store.get_contact(fp1) is None
            assert len(list(app.screen.query(ui.RevokeButton))) == 1
            assert len(app.screen.query("#cl_empty")) == 0

            remaining = next(iter(app.screen.query(ui.RevokeButton)))
            remaining.press()
            await settle(pilot, 4)
            app.screen.query_one("#yes", Button).press()
            await settle(pilot, 6)
            assert store.list_contacts() == []
            assert len(app.screen.query("#cl_empty")) == 1
            assert net.dropped == [fp1, fp2]

            app.screen.query_one("#cl_close", Button).press()
            await settle(pilot, 4)
            assert results[-1] is None

    run(go())


## ---------------------------------------------------------------- AddContactScreen


def test_add_contact_form_enter_navigation_submits_and_cancel_paths(env, monkeypatch):
    ident, store = env
    pub, fp = card()
    values = ("Bob", "10.0.0.1", pub, fp)

    async def go():
        app = _make_app(ident, store)
        results = []
        async with app.run_test(size=(120, 60)) as pilot:
            app.push_screen(ui.AddContactScreen(store, ident), results.append)
            await settle(pilot, 4)
            screen = app.screen
            for i, fid in enumerate(ui.AddContactScreen.FIELD_ORDER):
                inp = screen.query_one(f"#{fid}", Input)
                inp.focus()
                await pilot.pause(0.05)
                inp.value = values[i]
                await pilot.press("enter")
                await settle(pilot, 2)
            await settle(pilot, 8)
            assert results and results[-1] == "Bob"
            assert store.get_contact(fp) is not None

            app.push_screen(ui.AddContactScreen(store, ident), results.append)
            await settle(pilot, 4)
            app.screen.query_one("#form_cancel", Button).press()
            await settle(pilot, 4)
            assert results[-1] is None

            app.push_screen(ui.AddContactScreen(store, ident), results.append)
            await settle(pilot, 4)
            app.screen.action_cancel()
            await settle(pilot, 4)
            assert results[-1] is None

            # storage failure keeps the form open and shows a generic error
            monkeypatch.setattr(
                store,
                "add_contact",
                lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk full")),
            )
            pub2, fp2 = card()
            app.push_screen(ui.AddContactScreen(store, ident), results.append)
            await settle(pilot, 4)
            screen = app.screen
            for fid, val in zip(
                ui.AddContactScreen.FIELD_ORDER, ("Alice", "10.0.0.2", pub2, fp2)
            ):
                screen.query_one(f"#{fid}", Input).value = val
            screen.query_one("#form_add", Button).press()
            await settle(pilot, 6)
            assert "Cannot save the contact" in str(
                screen.query_one("#form_error", Static).render()
            )
            assert len(results) == 3

    run(go())


## ---------------------------------------------------------------- SettingsScreen


def test_settings_screen_without_onion_switch_persistence_and_close(env):
    ident, store = env

    async def go():
        app = _make_app(ident, store, onion=None)
        results = []
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(ui.SettingsScreen(), results.append)
            await settle(pilot, 4)
            screen = app.screen
            assert "unavailable" in str(
                screen.query_one("#tor_status", Static).render()
            )
            assert str(screen.query_one("#onion_address", Static).render()) == ""
            assert screen.query_one("#new_onion", Button).disabled
            assert screen.query_one("#use_tor_switch", Switch).value is False

            screen.query_one("#check_version_switch", Switch).value = True
            await settle(pilot, 4)
            assert ui.load_settings()[ui.SETTING_CHECK_VERSION] is True
            screen.query_one("#use_tor_switch", Switch).value = True
            await settle(pilot, 6)
            assert ui.load_settings()[ui.SETTING_USE_TOR] is True
            assert app.onion is None

            before = ui.load_settings()
            screen.on_switch_changed(
                SimpleNamespace(
                    switch=SimpleNamespace(id="other_switch"),
                    value=True,
                    stop=lambda: None,
                )
            )
            assert ui.load_settings() == before

            screen.query_one("#close", Button).press()
            await settle(pilot, 4)
            assert results[-1] is None

            app.push_screen(ui.SettingsScreen(), results.append)
            await settle(pilot, 4)
            app.screen.action_close()
            await settle(pilot, 4)
            assert results[-1] is None

    run(go())


def test_settings_screen_onion_error_state_and_regenerate_failure(env, monkeypatch):
    ident, store = env
    fake = FakeOnion(outcome=osvc.ERROR, address=ADDR, message="tor died")

    async def go():
        app = _make_app(ident, store, onion=fake)
        async with app.run_test(size=(120, 50)) as pilot:
            fake.state = osvc.ERROR
            app.push_screen(ui.SettingsScreen())
            await settle(pilot, 4)
            screen = app.screen
            rendered = str(screen.query_one("#tor_status", Static).render())
            assert "retry" in rendered and "error" in rendered
            assert not screen.query_one("#new_onion", Button).disabled

            monkeypatch.setattr(
                fake,
                "regenerate_key",
                lambda: (_ for _ in ()).throw(RuntimeError("nope")),
            )
            screen.query_one("#new_onion", Button).press()
            await settle(pilot, 4)
            assert isinstance(app.screen, ui.ConfirmScreen)
            app.screen.query_one("#yes", Button).press()
            await settle(pilot, 6)
            statusbar = str(app.query_one("#statusbar", Static).render())
            assert "Cannot create a new onion address: nope" in statusbar
            assert screen.query_one("#new_onion", Button) is not None

    run(go())


def test_settings_enables_new_onion_address_for_an_invalid_stored_key(env, monkeypatch):
    ident, store = env
    store.set_secret(osvc.SECRET_NAME, b"short")
    onion = osvc.OnionService(store, FakeNet())
    monkeypatch.setattr(
        osvc.tor_manager, "find_tor_binary", lambda *a, **k: "/bin/true"
    )

    assert onion.enable() is False
    assert onion.state == osvc.ERROR
    assert onion.address is None
    assert onion.stored_key_status == osvc.KEY_INVALID

    async def go():
        app = _make_app(ident, store, onion=onion)
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(ui.SettingsScreen())
            await settle(pilot, 4)
            screen = app.screen
            btn = screen.query_one("#new_onion", Button)
            assert not btn.disabled
            assert (
                "invalid"
                in str(screen.query_one("#onion_address", Static).render()).lower()
            )

            btn.press()
            await settle(pilot, 4)
            assert isinstance(app.screen, ui.ConfirmScreen)
            app.screen.query_one("#yes", Button).press()
            await settle(pilot, 10)
            assert onion.state != osvc.ERROR
            assert onion.address is not None
            assert onion.stored_key_status == osvc.KEY_VALID

    run(go())


## ---------------------------------------------------------------- TorSetupScreen


def test_tor_setup_screen_manual_plan_check_and_cancel(env, monkeypatch):
    ident, store = env
    plan = ui.tor_manager.InstallPlan(
        "Manual install", manual="install tor yourself", note="a note"
    )
    monkeypatch.setattr(ui.tor_manager, "get_install_plan", lambda *a, **k: plan)
    monkeypatch.setattr(ui.tor_manager, "find_tor_binary", lambda *a, **k: None)

    async def go():
        app = _make_app(ident, store)
        results = []
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(ui.TorSetupScreen(), results.append)
            await settle(pilot, 4)
            screen = app.screen
            assert len(screen.query("#install")) == 0
            assert "a note" in " ".join(str(w.render()) for w in screen.query(Static))
            screen.on_button_pressed(
                SimpleNamespace(button=SimpleNamespace(id="unknown"), stop=lambda: None)
            )
            await settle(pilot, 2)
            assert isinstance(app.screen, ui.TorSetupScreen)
            screen.query_one("#check", Button).press()
            await settle(pilot, 4)
            assert "still not found" in str(
                screen.query_one("#tor_result", Static).render()
            )
            screen.action_cancel()
            await settle(pilot, 4)
            assert results[-1] is False

    run(go())


def test_tor_setup_screen_install_paths(env, monkeypatch):
    ident, store = env
    plan = ui.tor_manager.InstallPlan("Auto install", commands=[["echo", "tor"]])
    monkeypatch.setattr(ui.tor_manager, "get_install_plan", lambda *a, **k: plan)
    monkeypatch.setattr(
        "builtins.input", lambda prompt="": (_ for _ in ()).throw(EOFError())
    )
    monkeypatch.setattr(ui.tor_manager, "run_install_plan", lambda plan: True)

    async def go():
        app = _make_app(ident, store)
        results = []
        async with app.run_test(size=(120, 50)) as pilot:
            app.push_screen(ui.TorSetupScreen(), results.append)
            await settle(pilot, 4)
            screen = app.screen
            assert len(screen.query("#install")) == 1

            # suspend unsupported in this terminal: message, no dismiss
            class Unsupported:
                def __enter__(self):
                    raise ui.SuspendNotSupported()

                def __exit__(self, *a):
                    return False

            monkeypatch.setattr(app, "suspend", lambda: Unsupported())
            screen.query_one("#install", Button).press()
            await settle(pilot, 4)
            assert (
                "cannot be suspended"
                in str(screen.query_one("#tor_result", Static).render()).lower()
            )

            # successful install, Tor found -> dismiss True
            monkeypatch.setattr(app, "suspend", lambda: contextlib.nullcontext())
            monkeypatch.setattr(
                ui.tor_manager, "find_tor_binary", lambda *a, **k: "/usr/bin/tor"
            )
            screen.query_one("#install", Button).press()
            await settle(pilot, 6)
            assert results[-1] is True

            # install completes but Tor still missing -> error message, then cancel
            monkeypatch.setattr(ui.tor_manager, "find_tor_binary", lambda *a, **k: None)
            app.push_screen(ui.TorSetupScreen(), results.append)
            await settle(pilot, 4)
            screen = app.screen
            screen.query_one("#install", Button).press()
            await settle(pilot, 6)
            assert "still not found after the installation" in str(
                screen.query_one("#tor_result", Static).render()
            )
            screen.query_one("#cancel", Button).press()
            await settle(pilot, 4)
            assert results[-1] is False

    run(go())


## ---------------------------------------------------------------- RedoubtApp actions


def test_app_menu_button_menu_settings_and_popup_guard(env):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 4)
            app.query_one("#menu_btn", Button).press()
            await settle(pilot, 4)
            assert isinstance(app.screen, ui.MenuScreen)
            app.screen.action_close()
            await settle(pilot, 4)

            app.menu_chosen("settings")
            await settle(pilot, 4)
            assert isinstance(app.screen, ui.SettingsScreen)
            app.screen.action_close()
            await settle(pilot, 4)

            app.menu_chosen("unknown-choice")
            await settle(pilot, 2)
            assert len(app.screen_stack) == 1

            app.action_open_menu()
            await settle(pilot, 4)
            assert isinstance(app.screen, ui.MenuScreen)
            before = len(app.screen_stack)
            app.action_open_menu()  # popup already open: no second dropdown
            await settle(pilot, 2)
            assert len(app.screen_stack) == before

    run(go())


def test_app_toggle_theme_updates_sidebar_and_open_history(env):
    ident, store = env
    pub, fp = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    store.store_message("m1", fp, "in", 1000, "hello")

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 6)
            app.current_contact = fp
            app.render_history(fp)
            await settle(pilot, 3)
            before_theme = app.theme
            app.action_toggle_theme()
            await settle(pilot, 3)
            assert app.theme != before_theme
            assert "Bob" in str(
                app._items[fp].query_one("#contact_text", Label).render()
            )
            log = app.query_one("#chatlog", RichLog)
            rendered = "\n".join(getattr(line, "text", str(line)) for line in log.lines)
            assert "Chat with Bob" in rendered

    run(go())


def test_action_toggle_theme_persists_immediately_and_refreshes_byte_counter(
    env, monkeypatch
):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 5)
            inp = app.query_one("#msg_input", Input)
            inp.value = "hello"
            await settle(pilot, 2)
            refreshed = []
            real_update = app.update_byte_counter

            def spy_update(text):
                refreshed.append(text)
                real_update(text)

            monkeypatch.setattr(app, "update_byte_counter", spy_update)
            before = app.theme
            app.action_toggle_theme()
            await settle(pilot, 2)
            assert app.theme != before
            assert (
                ui.load_settings()["theme"] == app.theme
            )  # saved without quit_confirmed()
            assert refreshed == ["hello"]

    run(go())


def test_app_clear_chat_action_and_confirmed_updates_item(env):
    ident, store = env
    pub, fp = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    store.store_message("m1", fp, "in", 1000, "unread", unreceived=1)

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 6)
            app.current_contact = None
            app.action_clear_chat()  # no contact selected: no dialog
            await settle(pilot, 2)
            assert len(app.screen_stack) == 1

            app.current_contact = fp
            app.action_clear_chat()
            await settle(pilot, 4)
            assert isinstance(app.screen, ui.ConfirmClearScreen)
            app.screen.query_one("#no", Button).press()
            await settle(pilot, 4)
            assert [m["text"] for m in store.get_history(fp)] == ["unread"]

            app.action_clear_chat()
            await settle(pilot, 4)
            app.screen.query_one("#yes", Button).press()
            await settle(pilot, 6)
            assert store.get_history(fp) == []
            item = app._items[fp]
            assert (
                item.preview == ""
                and item.preview_time == ""
                and item.unread_count == 0
            )

    run(go())


def test_app_request_quit_and_quit_confirmed_saves_theme(env, monkeypatch):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        exits = []
        monkeypatch.setattr(app, "exit", lambda *a, **k: exits.append(a))
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 4)
            app.action_request_quit()
            await settle(pilot, 4)
            assert isinstance(app.screen, ui.ConfirmQuitScreen)
            app.screen.query_one("#no", Button).press()
            await settle(pilot, 4)
            assert exits == []

            ui.save_settings({ui.SETTING_CHECK_VERSION: True})
            app.theme = "nord"
            app.action_request_quit()
            await settle(pilot, 4)
            app.screen.query_one("#yes", Button).press()
            await settle(pilot, 4)
            assert exits == [()]
            assert ui.load_settings() == {
                "theme": "nord",
                ui.SETTING_CHECK_VERSION: True,
            }
            app.quit_confirmed(False)
            assert exits == [()]

    run(go())


def test_app_revoke_contact_handles_network_errors_and_current_chat(env):
    ident, store = env
    pub, fp = card()
    pub2, fp2 = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    store.add_contact(fp2, "Alice", "10.0.0.2", 60717, pub2)
    store.store_message("old", fp, "in", 1000, "old chat")

    class BrokenDropNet(FakeNet):
        def drop_contact(self, cid):
            raise RuntimeError("network boom")

    async def go():
        net = BrokenDropNet()
        app = _make_app(ident, store, net)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 6)
            app.current_contact = fp
            app.render_history(fp)
            await settle(pilot, 3)
            app.revoke_contact(fp)
            await settle(pilot, 4)
            assert store.get_contact(fp) is None and store.get_history(fp) == []
            assert app.current_contact is None
            assert len(app.query_one("#chatlog", RichLog).lines) == 0
            assert "revoked" in str(app.query_one("#statusbar", Static).render())

            # network without drop_contact(): revoke must still delete the contact
            net.drop_contact = None
            app.revoke_contact(fp2)
            await settle(pilot, 4)
            assert store.get_contact(fp2) is None
            assert "revoked" in str(app.query_one("#statusbar", Static).render())

    run(go())


def test_set_use_tor_without_onion_and_start_onion_noops(env, monkeypatch):
    ident, store = env
    app_none = _make_app(ident, store, onion=None)
    app_none.set_use_tor(True)
    assert ui.load_settings()[ui.SETTING_USE_TOR] is True
    calls = []
    monkeypatch.setattr(
        app_none, "run_worker", lambda fn, *a, **k: calls.append((fn, k))
    )
    app_none.start_onion()
    assert calls == []

    fake = FakeOnion(outcome=osvc.OFF)
    app = _make_app(ident, store, onion=fake)
    monkeypatch.setattr(app, "run_worker", lambda fn, *a, **k: calls.append((fn, k)))
    fake.state = osvc.READY
    app.start_onion()
    fake.state = osvc.STARTING
    app.start_onion()
    assert calls == []
    fake.state = osvc.OFF
    app.start_onion()
    assert [fn for fn, _ in calls] == [app._enable_onion_worker]
    calls.clear()
    app.set_use_tor(False)
    assert [fn for fn, _ in calls] == [app._disable_onion_worker]
    assert ui.load_settings()[ui.SETTING_USE_TOR] is False


def test_onion_disable_done_reconciles_a_pending_toggle_on(env, monkeypatch):
    ident, store = env
    fake = FakeOnion(outcome=osvc.OFF)

    async def go():
        app = _make_app(ident, store, onion=fake)
        started = []
        monkeypatch.setattr(app, "start_onion", lambda: started.append(True))
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 4)
            ui.save_settings({ui.SETTING_USE_TOR: True})
            fake.state = osvc.OFF
            app._onion_disable_done()  # desired state is ON, actual OFF: re-apply
            await settle(pilot, 2)
            assert started == [True]

            started.clear()
            ui.save_settings({ui.SETTING_USE_TOR: False})
            app._onion_disable_done()  # desired state is OFF: do not restart Tor
            await settle(pilot, 2)
            assert started == []

    run(go())


def test_enable_disable_workers_handle_exceptions_and_closed_app(env, monkeypatch):
    ident, store = env
    fake = FakeOnion()
    app = _make_app(ident, store, onion=fake)
    calls = []
    monkeypatch.setattr(app, "call_from_thread", lambda fn, *a: calls.append((fn, a)))
    monkeypatch.setattr(
        fake, "enable", lambda: (_ for _ in ()).throw(RuntimeError("enable boom"))
    )
    app._enable_onion_worker()
    assert calls[0][0] == app._onion_enable_done

    calls.clear()
    monkeypatch.setattr(
        fake, "disable", lambda: (_ for _ in ()).throw(RuntimeError("disable boom"))
    )
    app._disable_onion_worker()
    assert calls[0][0] == app._onion_disable_done

    monkeypatch.setattr(
        app,
        "call_from_thread",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("app closed")),
    )
    app._enable_onion_worker()
    app._disable_onion_worker()

    app._onion_enable_done()  # app not running: ignored
    app._onion_disable_done()


def test_onion_enable_done_states(env):
    ident, store = env
    fake = FakeOnion()

    async def go():
        app = _make_app(ident, store, onion=fake)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 6)
            statusbar = app.query_one("#statusbar", Static)
            fake.state = osvc.READY
            fake.address = ADDR
            app._onion_enable_done()
            await settle(pilot, 3)
            assert ADDR in str(statusbar.render())

            fake.state = osvc.NEED_INSTALL
            app._onion_enable_done()
            await settle(pilot, 4)
            assert isinstance(app.screen, ui.TorSetupScreen)
            before = len(app.screen_stack)
            app._onion_enable_done()  # helper already open: not pushed twice
            await settle(pilot, 2)
            assert len(app.screen_stack) == before
            app.screen.action_cancel()
            await settle(pilot, 4)

            fake.state = osvc.ERROR
            fake.message = "<tor boom>"
            app._onion_enable_done()
            await settle(pilot, 3)
            rendered = str(statusbar.render())
            assert "failed" in rendered and "tor boom" in rendered

            fake.state = osvc.OFF
            statusbar.update("sentinel")
            app._onion_enable_done()
            await settle(pilot, 2)
            assert "sentinel" in str(statusbar.render())

    run(go())


def test_contact_added_none_is_ignored_and_ready_onion_has_no_tor_off_note(env):
    ident, store = env
    pub, fp = card()

    async def go():
        fake = FakeOnion(outcome=osvc.READY, address=ADDR)
        fake.state = osvc.READY
        app = _make_app(ident, store, onion=fake)
        app.contact_added(None)  # no-op, does not touch widgets
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 4)
            store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
            app.contact_added("(On) Bob")
            await settle(pilot, 4)
            statusbar = str(app.query_one("#statusbar", Static).render())
            assert "(On) Bob" in statusbar and "Tor is off" not in statusbar

    run(go())


## ---------------------------------------------------------------- version check


def test_on_mount_runs_version_check_when_enabled_and_ignores_unknown_saved_theme(
    env, monkeypatch
):
    ident, store = env
    ui.save_settings({ui.SETTING_CHECK_VERSION: True, "theme": "does-not-exist"})
    monkeypatch.setattr(
        ui.update_check,
        "fetch_latest_version",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")),
    )

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 30)
            assert app.theme == "python"
            assert "Version check failed" in str(
                app.query_one("#statusbar", Static).render()
            )

    run(go())


def test_check_version_worker_and_version_check_done_paths(env, monkeypatch):
    ident, store = env
    app = _make_app(ident, store)
    calls = []
    monkeypatch.setattr(app, "call_from_thread", lambda fn, *a: calls.append((fn, a)))
    monkeypatch.setattr(
        ui.update_check, "fetch_latest_version", lambda *a, **k: "9.9.9"
    )
    app._check_version_worker()
    assert calls == [(app._version_check_done, ("9.9.9",))]

    calls.clear()
    monkeypatch.setattr(
        ui.update_check,
        "fetch_latest_version",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("net down")),
    )
    app._check_version_worker()
    assert calls == [(app._version_check_done, (None,))]

    monkeypatch.setattr(
        ui.update_check, "fetch_latest_version", lambda *a, **k: "9.9.9"
    )
    monkeypatch.setattr(
        app,
        "call_from_thread",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("closed")),
    )
    app._check_version_worker()

    app._version_check_done("9.9.9")  # app not running: ignored

    monkeypatch.setattr(ui, "__version__", "1.2.3")
    real_classify = ui.update_check.classify

    async def go():
        a = _make_app(ident, store)
        async with a.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 5)
            statusbar = a.query_one("#statusbar", Static)
            a._version_check_done("1.2.3")  # same version: silent
            await settle(pilot, 2)
            assert str(statusbar.render()) == ""

            a._version_check_done(None)  # failed check
            await settle(pilot, 2)
            assert "Version check failed" in str(statusbar.render())

            monkeypatch.setattr(
                ui.update_check,
                "classify",
                lambda *args: (_ for _ in ()).throw(
                    update_check.UpdateCheckError("bad data")
                ),
            )
            a._version_check_done("1.2.3")
            await settle(pilot, 2)
            assert "Version check failed" in str(statusbar.render())
            monkeypatch.setattr(ui.update_check, "classify", real_classify)

            a.push_screen(ui.AboutScreen())  # popup open: statusbar only
            await settle(pilot, 4)
            a._version_check_done("1.2.4")
            await settle(pilot, 2)
            rendered = str(statusbar.render())
            assert "Version check: latest release is 1.2.4, installed 1.2.3" in rendered
            assert isinstance(a.screen, ui.AboutScreen)
            a.screen.action_close()
            await settle(pilot, 4)

            a._version_check_done("1.2.4")  # update popup
            await settle(pilot, 4)
            assert (
                isinstance(a.screen, ui.VersionNoticeScreen)
                and a.screen._kind == "update"
            )
            a.screen.action_close()
            await settle(pilot, 4)

            a._version_check_done("1.2.2")  # regression popup
            await settle(pilot, 4)
            assert (
                isinstance(a.screen, ui.VersionNoticeScreen)
                and a.screen._kind == "regression"
            )
            a.screen.action_close()
            await settle(pilot, 4)

    run(go())


## ---------------------------------------------------------------- textbox


def test_byte_counter_input_changed_and_threshold_boundaries(env):
    ident, store = env

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 5)
            counter = app.query_one("#byte_counter", Static)
            app.on_input_changed(
                SimpleNamespace(input=SimpleNamespace(id="add_name"), value="ignored")
            )
            assert f"0/{proto.MAX_MESSAGE_BYTES}" in str(counter.render())

            app.on_input_changed(
                SimpleNamespace(input=SimpleNamespace(id="msg_input"), value="hi")
            )
            assert f"2/{proto.MAX_MESSAGE_BYTES}" in str(counter.render())

            inp = app.query_one("#msg_input", Input)
            inp.value = "abc"
            await settle(pilot, 3)
            assert f"3/{proto.MAX_MESSAGE_BYTES}" in str(counter.render())

            app.update_byte_counter(
                "à" * 1150
            )  # 2300 bytes: at the warning threshold, not over it
            assert f"2300/{proto.MAX_MESSAGE_BYTES}" in str(counter.render())
            app.update_byte_counter("à" * 1151)  # 2302 bytes: warning branch
            assert f"2302/{proto.MAX_MESSAGE_BYTES}" in str(counter.render())

    run(go())


def test_message_submission_edge_cases_and_success(env):
    ident, store = env
    pub, fp = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    net = FakeNet()

    async def go():
        app = _make_app(ident, store, net)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 5)
            inp = app.query_one("#msg_input", Input)
            statusbar = app.query_one("#statusbar", Static)

            app.current_contact = None
            inp.value = "hello"
            app.on_input_submitted(SimpleNamespace(value="hello", input=inp))
            assert net.sent == [] and inp.value == "hello"

            app.current_contact = fp
            inp.value = "   "
            app.on_input_submitted(SimpleNamespace(value="   ", input=inp))
            assert net.sent == [] and inp.value == "   "

            too_long = "à" * 1251  # 2502 UTF-8 bytes: over the limit
            inp.value = too_long
            app.on_input_submitted(SimpleNamespace(value=too_long, input=inp))
            await settle(pilot, 2)
            assert "too long" in str(statusbar.render()).lower()
            assert net.sent == [] and inp.value == too_long

            ok_text = "à" * 1250  # exactly 2500 bytes: accepted
            inp.value = ok_text
            app.on_input_submitted(SimpleNamespace(value=ok_text, input=inp))
            await settle(pilot, 2)
            assert (
                len(net.sent) == 1
                and net.sent[0][0] == fp
                and net.sent[0][1] == ok_text
            )
            assert inp.value == ""

            inp.value = "  hello  "
            app.on_input_submitted(SimpleNamespace(value="  hello  ", input=inp))
            await settle(pilot, 2)
            assert len(net.sent) == 2
            assert net.sent[1][1] == "hello" and net.sent[1][2]
            assert [m["text"] for m in store.get_history(fp)] == [ok_text, "hello"]
            assert app._items[fp].preview == "hello"
            assert inp.value == ""

    run(go())


def test_failed_outgoing_enqueue_leaves_no_history_and_does_not_send(env, monkeypatch):
    ident, store = env
    pub, fp = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    net = FakeNet()

    def fail(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(store, "enqueue_outgoing_message", fail)

    async def go():
        app = _make_app(ident, store, net)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 5)
            app.current_contact = fp
            inp = app.query_one("#msg_input", Input)
            inp.value = "hello"
            app.on_input_submitted(SimpleNamespace(value="hello", input=inp))
            await settle(pilot, 2)
            assert net.sent == []
            assert store.get_history(fp) == []
            assert not store.has_pending(fp)
            assert inp.value == "hello"
            assert (
                "cannot send"
                in str(app.query_one("#statusbar", Static).render()).lower()
            )

    run(go())


def test_send_text_failure_after_enqueue_is_caught_and_ui_still_updates(
    env, monkeypatch
):
    ident, store = env
    pub, fp = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    net = FakeNet()

    def fail(*args, **kwargs):
        raise RuntimeError("network start failed")

    monkeypatch.setattr(net, "send_text", fail)

    async def go():
        app = _make_app(ident, store, net)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 5)
            app.current_contact = fp
            inp = app.query_one("#msg_input", Input)
            inp.value = "hello"
            app.on_input_submitted(SimpleNamespace(value="hello", input=inp))
            await settle(pilot, 2)
            history = store.get_history(fp)
            assert [m["text"] for m in history] == ["hello"]
            assert store.get_pending_ids(fp) == {history[0]["id"]}
            assert app._items[fp].preview == "hello"
            assert inp.value == ""
            assert (
                "pending" in str(app.query_one("#statusbar", Static).render()).lower()
            )

    run(go())


## ---------------------------------------------------------------- sidebar / history / callbacks


def test_sidebar_reload_selection_preview_and_render_history(env, monkeypatch):
    ident, store = env
    pub, fp = card()
    pub2, fp2 = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    store.add_contact(fp2, "Alice", "10.0.0.2", 60717, pub2)
    store.store_message("m1", fp, "in", 1000, "hello [red]markup", unreceived=1)
    store.store_message("m2", fp, "out", 2000, "pending out")
    store.enqueue_outbox("m2", fp, "pending out")
    store.store_message("m3", fp, "out", 3000, "acked out")

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(140, 60)) as pilot:
            await settle(pilot, 8)
            item = app._items[fp]
            assert item.preview == "acked out" and item.preview_time != ""
            assert item.unread_count == 1

            app.current_contact = "f" * 64
            app.restore_selection()  # current contact not in sidebar: no-op
            app.current_contact = fp
            app.reload_contacts()
            await settle(pilot, 8)
            lv = app.query_one("#contacts", ListView)
            assert lv.index == list(app._items).index(fp)

            app.render_history(fp)
            await settle(pilot, 4)
            log = app.query_one("#chatlog", RichLog)
            rendered = "\n".join(getattr(line, "text", str(line)) for line in log.lines)
            assert "You: pending out" in rendered
            assert "You: acked out" in rendered
            assert "hello [red]markup" in rendered

            real_get_history = store.get_history
            monkeypatch.setattr(
                store,
                "get_history",
                lambda cid, limit=200: (
                    real_get_history(cid, limit) + real_get_history(cid, limit)[:1]
                ),
            )
            app.render_history(fp)
            await settle(pilot, 3)
            monkeypatch.setattr(store, "get_history", real_get_history)

            app.current_contact = None
            app.on_list_view_selected(
                SimpleNamespace(item=object())
            )  # not a ContactItem: ignored
            assert app.current_contact is None

            app.on_list_view_selected(SimpleNamespace(item=app._items[fp]))
            await settle(pilot, 3)
            assert app.current_contact == fp
            assert store.count_unread_messages(fp) == 0
            assert app._items[fp].unread_count == 0
            assert app.query_one("#msg_input", Input).has_focus

            app.update_preview("f" * 64, "unknown", 123)  # unknown contact: ignored
            app._items[fp].unread_count = 5
            app.update_preview(fp, "preview text")  # no timestamp: now; keep unread
            assert app._items[fp].preview == "preview text"
            assert (
                app._items[fp].preview_time != "" and app._items[fp].unread_count == 5
            )
            app.update_preview(fp, "with time", 1700000000000, unread_count=2)
            assert app._items[fp].unread_count == 2
            assert app._items[fp].preview_time == datetime.fromtimestamp(
                1700000000
            ).strftime("%H:%M")

    run(go())


def test_network_callback_wrappers_and_ui_thread_guards(env, monkeypatch):
    ident, store = env
    app = _make_app(ident, store)
    recorded = []
    monkeypatch.setattr(
        app, "call_from_thread", lambda fn, *a: recorded.append((fn, a))
    )
    app.on_message("fp", "text", 123)
    app.on_status("fp", "online")
    app.on_ack("fp", "mid")
    app.on_statusbar_message("fp", "msg")
    assert [fn for fn, _ in recorded] == [
        app.on_message_ui,
        app.on_status_ui,
        app.on_ack_ui,
        app.on_statusbar_message_ui,
    ]
    assert recorded[0][1] == ("fp", "text", 123)

    monkeypatch.setattr(
        app,
        "call_from_thread",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("closed")),
    )
    app.on_message("fp", "text", 1)
    app.on_status("fp", "online")
    app.on_ack("fp", "id")
    app.on_statusbar_message("fp", "m")

    # UI-thread handlers must be safe no-ops when the app is not running
    app.on_message_ui("fp", "text", 1)
    app.on_status_ui("fp", "online")
    app.on_ack_ui("fp", "id")
    app.on_statusbar_message_ui("fp", "msg")


def test_ui_callbacks_running_app(env, monkeypatch):
    ident, store = env
    pub, fp = card()
    pub2, fp2 = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    store.add_contact(fp2, "Alice", "10.0.0.2", 60717, pub2)

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(140, 60)) as pilot:
            await settle(pilot, 8)
            store.store_message("in1", fp, "in", 1000, "hi", unreceived=1)
            app.current_contact = fp
            app.on_message_ui(fp, "hi", 1000)
            await settle(pilot, 3)
            assert store.count_unread_messages(fp) == 0
            assert app._items[fp].status == "online"
            assert app._items[fp].preview == "hi"

            store.store_message("in2", fp2, "in", 2000, "unread msg", unreceived=1)
            app.current_contact = fp
            app.on_message_ui(fp2, "unread msg", 2000)
            await settle(pilot, 3)
            item2 = app._items[fp2]
            assert (
                item2.unread_count == 1
                and item2.status == "online"
                and item2.preview == "unread msg"
            )

            app.on_message_ui("f" * 64, "x", 3000)  # unknown contact
            await settle(pilot, 2)

            app.on_status_ui(fp, "offline")
            assert app._items[fp].status == "offline"
            app.on_status_ui(fp, "bogus")
            assert app._items[fp].status == "offline"
            app.on_status_ui("f" * 64, "online")

            rendered_for = []
            monkeypatch.setattr(app, "render_history", lambda f: rendered_for.append(f))
            app.current_contact = fp
            app.on_ack_ui(fp, "m1")
            app.on_ack_ui(fp2, "m2")
            assert rendered_for == [fp]

            statusbar = app.query_one("#statusbar", Static)
            app.on_statusbar_message_ui(fp, "hello [red]x")
            await settle(pilot, 2)
            rendered = str(statusbar.render())
            assert fp[:16] in rendered and "hello" in rendered
            app.on_statusbar_message_ui(fp + "-onion", "onion msg")
            await settle(pilot, 2)
            rendered = str(statusbar.render())
            assert cv.ONION_NAME_PREFIX in rendered and (fp + "-onion")[:16] in rendered

            real_render = app.render_history
            monkeypatch.setattr(app, "render_history", lambda fingerprint: None)
            app.current_contact = "f" * 64
            app.on_message_ui(
                "f" * 64, "unknown current", 4000
            )  # no sidebar item: nothing to crash or update
            monkeypatch.setattr(app, "render_history", real_render)

    run(go())


def test_render_history_and_callbacks_survive_a_missing_sidebar_item(env):
    ident, store = env
    pub, fp = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    store.store_message("m1", fp, "in", 1000, "hello")
    stale = "f" * 64

    async def go():
        app = _make_app(ident, store)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 6)
            app.current_contact = stale
            app.render_history(stale)  # no KeyError
            await settle(pilot, 2)
            assert len(app.query_one("#chatlog", RichLog).lines) == 0
            app.on_message_ui(stale, "late", 2000)
            await settle(pilot, 2)
            app.on_ack_ui(stale, "m1")
            await settle(pilot, 2)

            app.current_contact = fp
            app.render_history(fp)
            await settle(pilot, 3)
            assert len(app.query_one("#chatlog", RichLog).lines) > 0
            store.delete_contact(fp)  # vanished externally
            app.reload_contacts()
            await settle(pilot, 3)
            assert app.current_contact is None
            assert len(app.query_one("#chatlog", RichLog).lines) == 0

    run(go())


## ---------------------------------------------------------------- extra edge cases


def test_contact_item_truncation_with_huge_unread_badge_never_negative(monkeypatch):
    monkeypatch.setattr(
        ui.ContactItem,
        "app",
        SimpleNamespace(current_theme=SimpleNamespace(success="green")),
        raising=False,
    )
    item = ui.ContactItem(
        "f" * 64, "Bob", preview="x" * 50, preview_time="12:00", unread_count=123456
    )
    plain = Text.from_markup(item.format_label()).plain
    assert "..." in plain and "123456" in plain


def test_message_submission_four_byte_emoji_limit_boundary(env):
    ident, store = env
    pub, fp = card()
    store.add_contact(fp, "Bob", "10.0.0.1", 60717, pub)
    net = FakeNet()
    max_emoji = "😀" * 625  # 4 UTF-8 bytes each -> exactly 2500 bytes
    over_emoji = "😀" * 626  # 2504 bytes -> over the limit

    async def go():
        app = _make_app(ident, store, net)
        async with app.run_test(size=(120, 50)) as pilot:
            await settle(pilot, 5)
            inp = app.query_one("#msg_input", Input)
            app.current_contact = fp
            inp.value = over_emoji
            app.on_input_submitted(SimpleNamespace(value=over_emoji, input=inp))
            await settle(pilot, 2)
            assert net.sent == [] and inp.value == over_emoji
            assert (
                "too long" in str(app.query_one("#statusbar", Static).render()).lower()
            )

            inp.value = max_emoji
            app.on_input_submitted(SimpleNamespace(value=max_emoji, input=inp))
            await settle(pilot, 2)
            assert len(net.sent) == 1 and net.sent[0][1] == max_emoji
            assert [m["text"] for m in store.get_history(fp)] == [max_emoji]
            assert inp.value == ""

    run(go())
