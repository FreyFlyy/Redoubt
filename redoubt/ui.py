# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only

"""
UI module for Redoubt
"""

import json
import os
from datetime import datetime
from typing import ClassVar

from rich.markup import escape
from textual.app import App, ComposeResult, SuspendNotSupported
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Header,
    Input,
    Label,
    ListItem,
    ListView,
    OptionList,
    RichLog,
    Static,
    Switch,
)
from textual.widgets.option_list import Option

from . import __version__, contact_validation, tor_manager, update_check
from . import ghost as ghost_mod
from . import logger as logger_mod
from . import onion_service as onion_service_mod
from . import protocol as proto
from .network import DEFAULT_PORT
from .themes import AMETHYST, HELL, NORD, PYTHON

logger = logger_mod.get_logger(__name__)


## Variables

SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".redoubt", "settings.json")
SETTING_CHECK_VERSION = "check_version_at_launch"  # settings.json key (bool, off by default)
SETTING_USE_TOR = (
    "use_tor_onion"  # settings.json key (bool, off by default): Tor is neither required nor started while off
)

BYTE_COUNTER_WARNING_THRESHOLD = 2300  # threshold for "approaching max bytes"


## Settings


def load_settings() -> dict:
    """Load saved settings"""
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (
        OSError,
        ValueError,
    ):  # unreadable, invalid JSON or invalid UTF-8 (JSONDecodeError and UnicodeDecodeError are ValueErrors)
        return {}
    return (
        data if isinstance(data, dict) else {}
    )  # a valid JSON that is not an object (list, string...) is not a settings file


def save_settings(data: dict):
    """Save current settings (atomic: a failure never leaves a truncated settings.json)"""
    tmp_file = SETTINGS_FILE + ".tmp"
    try:
        os.makedirs(os.path.dirname(SETTINGS_FILE), mode=0o700, exist_ok=True)
        fd = os.open(
            tmp_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600
        )  # 0o600 from the first byte (no umask window)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        try:
            os.chmod(tmp_file, 0o600)  # also tightens a leftover temp file created by an older run
        except OSError:
            pass  # best-effort on Windows, where chmod has limited effect
        os.replace(tmp_file, SETTINGS_FILE)  # atomic rename: readers see the old or the new file, never a partial one
    except (
        OSError,
        TypeError,
        ValueError,
    ):  # TypeError/ValueError: data is not JSON-serializable
        logger.exception(f"Cannot save current settings ({SETTINGS_FILE})")
        try:
            os.remove(tmp_file)
        except OSError:
            pass


## Contact item class


class ContactItem(ListItem):
    def __init__(
        self,
        fingerprint,
        name,
        status="offline",
        preview="",
        preview_time="",
        unread_count=0,
    ):
        super().__init__()
        self.fingerprint = fingerprint
        self.contact_name = name
        self.status = status
        self.preview = preview
        self.preview_time = preview_time
        self.unread_count = unread_count

    def compose(self) -> ComposeResult:
        """Compose label for this contact"""
        yield Label(self.format_label(), id="contact_text")

    def format_label(self):
        """Format contact label (name, status, new message indicator and last message preview, sent or received)"""
        dot = "●" if self.status == "online" else "○"

        theme = self.app.current_theme
        success_color = theme.success
        dot_color = success_color if self.status == "online" else "muted"

        unreceived_badge = (  # if has unread messages
            f" [b {success_color}][ NEW ][/]" if self.unread_count > 0 else ""
        )

        if self.preview:  # if has a preview (last message, sent or received)
            max_line_width = 28

            # Get badge string length
            if self.unread_count > 0:
                badge_str = f"({self.unread_count})"
                reserved_badge_len = len(badge_str) + 1  # +1 as padding
            else:
                badge_str = ""
                reserved_badge_len = 0

            # Calculate max left length for the message
            max_left_len = max_line_width - reserved_badge_len

            # Calculate time prefix length
            time_prefix = f"[{self.preview_time}] "
            prefix_len = len(time_prefix)

            # Calculate max text length
            max_text_len = max_left_len - prefix_len

            preview_text = self.preview
            if len(preview_text) > max_text_len:  # if the message would exceed max available length, shorten with ...
                truncated_len = max(0, max_text_len - 3)
                preview_text = preview_text[:truncated_len] + "..."

            # Escape content
            preview_text_safe = escape(preview_text)
            left_side = f"{time_prefix}{preview_text_safe}"

            if self.unread_count > 0:  # right-align the bubble
                left_side_formatted = f"[b {success_color}]{left_side}[/]"
                bubble = f"[b {success_color}]{badge_str}[/]"
                raw_len = len(left_side) + len(badge_str)
                spaces_needed = max(1, max_line_width - raw_len)
                spaces = " " * spaces_needed
                return (
                    f"[{dot_color}]{dot}[/] [b]{escape(self.contact_name)}[/]{unreceived_badge}\n"
                    f"   {left_side_formatted}{spaces}{bubble}"
                )
            else:
                return f"[{dot_color}]{dot}[/] [b]{escape(self.contact_name)}[/]\n   [dim]{left_side}[/]"

        # if there are no messages (or the chat was cleared), only return first line
        return f"[{dot_color}]{dot}[/] [b]{escape(self.contact_name)}[/]{unreceived_badge}"

    def set_status(self, status):
        """Sets offline/online status for the contact"""
        self.status = status
        self.query_one("#contact_text", Label).update(self.format_label())

    def set_unread_count(self, count: int):
        """Sets the number of unread messages from a contact"""
        self.unread_count = count
        self.query_one("#contact_text", Label).update(self.format_label())


## Model CSS block for popups

MODAL_CSS = """
ConfirmClearScreen, ConfirmQuitScreen, ConfirmRevokeScreen, ConfirmScreen, AboutScreen, VersionNoticeScreen {
    align: center middle;
    background: $background 60%;
}

#dialog {
    width: 60;
    height: auto;
    min-height: 10;
    background: $panel;
    padding: 1 2;
    align: center middle;
}

#dialog Label {
    margin-bottom: 2;
    text-align: center;
    width: 100%;
}

#buttons_row {
    height: auto;
    align: center middle;
}

#buttons_row Button {
    margin: 0 1;
    width: 20;
}

#buttons_row Button.neutral {
    background: $surface;
    color: $text-muted;
}

#buttons_row Button.neutral:hover {
    background: $surface-lighten-1;
    color: $text;
}

#buttons_row Button.neutral:focus {
    text-style: none;           /* no highlight */
}
"""


## Confirm clear history class


class ConfirmClearScreen(ModalScreen):
    # Set CSS
    CSS = MODAL_CSS

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "no", show=False)]

    def compose(self) -> ComposeResult:
        """Compose the popup"""
        with Vertical(id="dialog"):
            yield Label(
                "[b]Warning![/]\n\nDo you really want to clear all chat history for this contact?\n\n"
                "Messages not yet delivered will be discarded and will not be sent."
            )
            with Horizontal(id="buttons_row"):
                # avoid highlighting the "dangerous" button
                yield Button("Yes", id="yes", classes="neutral")
                yield Button("No", id="no", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Set behaviour when pressing different buttons"""
        event.stop()
        if event.button.id == "yes":
            self.dismiss(True)
        else:
            self.dismiss(False)

    def action_no(self) -> None:
        self.dismiss(False)


## Confirm quit app class


class ConfirmQuitScreen(ModalScreen):
    # Set CSS
    CSS = MODAL_CSS

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "no", show=False)]

    def compose(self) -> ComposeResult:
        """Compose the popup"""
        with Vertical(id="dialog"):
            yield Label("[b]Exit application[/]\n\nDo you want to quit Redoubt?")
            with Horizontal(id="buttons_row"):
                # avoid highlighting the "dangerous" button
                yield Button("Yes", id="yes", classes="neutral")
                yield Button("No", id="no", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Set behaviour when pressing different buttons"""
        event.stop()
        if event.button.id == "yes":
            self.dismiss(True)
        else:
            self.dismiss(False)

    def action_no(self) -> None:
        self.dismiss(False)


## Generic confirm class


class ConfirmScreen(ModalScreen):
    """Yes/No popup with a custom text (markup). Dismisses with True only on Yes"""

    CSS = MODAL_CSS

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "no", show=False)]

    def __init__(self, text: str):
        super().__init__()
        self._text = text

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label(self._text)
            with Horizontal(id="buttons_row"):
                yield Button("Yes", id="yes", classes="neutral")
                yield Button("No", id="no", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(event.button.id == "yes")

    def action_no(self) -> None:
        self.dismiss(False)


## Menu dropdown class


class MenuScreen(ModalScreen):
    """Dropdown anchored under the top-left menu button. Dismisses with the chosen option id (or None)"""

    CSS = """
    MenuScreen {
        align: left top;
        background: $background 0%;
    }

    #main_menu {
        width: 24;
        height: auto;
        margin: 2 0 0 0;
        background: $panel;
        border: tall $secondary;
    }
    """

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "close", show=False)]

    def compose(self) -> ComposeResult:
        """Compose the dropdown"""
        yield OptionList(
            Option("About", id="about"),
            Option("Show card", id="show_card"),
            Option("Contact list", id="contacts"),
            Option("Add contact", id="add"),
            Option("Settings", id="settings"),
            id="main_menu",
        )

    def on_mount(self) -> None:
        self.query_one(OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        event.stop()
        self.dismiss(event.option.id)

    def on_click(self, event) -> None:
        """Click outside the dropdown closes it"""
        widget, _region = self.get_widget_at(event.screen_x, event.screen_y)
        if widget is self:
            self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


## About class


class AboutScreen(ModalScreen):
    CSS = MODAL_CSS

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "close", show=False)]

    def compose(self) -> ComposeResult:
        """Compose the popup"""
        with Vertical(id="dialog"):
            yield Label(f"👤 Francesco Scolz\nRedoubt {__version__}\n📄 AGPL 3.0")
            with Horizontal(id="buttons_row"):
                yield Button("Close", id="close", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss()

    def action_close(self) -> None:
        self.dismiss()


## Settings class


class SettingsScreen(ModalScreen):
    """Settings popup. Every change is saved immediately"""

    CSS = """
    SettingsScreen {
        align: center middle;
        background: $background 60%;
    }

    #settings_dialog {
        width: 72;
        height: auto;
        max-height: 95vh;
        background: $panel;
        padding: 1 2;
    }

    #settings_title {
        width: 100%;
        text-align: center;
        margin-bottom: 1;
    }

    .setting_row {
        height: auto;
    }

    .setting_row Label {
        width: 1fr;
        height: 3;
        content-align: left middle;
    }

    .settings_hint {
        margin-bottom: 1;
        color: $text-muted;
    }

    #tor_status, #onion_address {
        height: auto;
    }

    #settings_buttons {
        height: auto;
        align: center middle;
        margin-top: 1;
    }

    #settings_buttons Button {
        margin: 0 1;
    }
    """

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "close", show=False)]

    def compose(self) -> ComposeResult:
        """Compose the popup"""
        settings = load_settings()
        with Vertical(id="settings_dialog"):
            yield Label("[b]Settings[/]", id="settings_title")
            with Horizontal(classes="setting_row"):
                yield Label("Check version at launch")
                yield Switch(
                    value=settings.get(SETTING_CHECK_VERSION) is True,
                    id="check_version_switch",
                )
            yield Static(
                "Contacts api.github.com at every launch: GitHub sees your IP address. Off by default.",
                classes="settings_hint",
            )
            with Horizontal(classes="setting_row"):
                yield Label("Use Tor/Onion network")
                yield Switch(value=settings.get(SETTING_USE_TOR) is True, id="use_tor_switch")
            yield Static(
                "Lets you add .onion contacts and be reached at your own .onion address without opening any port. "
                "IP contacts are NOT sent through Tor. Off by default: while off, Tor is not needed, not installed and "
                "not started.",
                classes="settings_hint",
            )
            yield Static("", id="tor_status")
            yield Static("", id="onion_address")
            with Horizontal(id="settings_buttons"):
                yield Button("New onion address", id="new_onion", disabled=True)
                yield Button("Close", id="close", variant="primary")

    def on_mount(self) -> None:
        self._refresh()
        self.set_interval(0.5, self._refresh)  # Tor start/bootstrap runs in a worker thread: poll its state

    def _onion(self):
        return getattr(self.app, "onion", None)

    def _refresh(self) -> None:
        """Show the live onion state (status, own address) and keep the switch in sync with the saved setting"""
        onion = self._onion()
        status = self.query_one("#tor_status", Static)
        address = self.query_one("#onion_address", Static)
        new_btn = self.query_one("#new_onion", Button)
        switch = self.query_one("#use_tor_switch", Switch)

        wanted = load_settings().get(SETTING_USE_TOR) is True
        if switch.value != wanted:  # e.g. the user cancelled the Tor install helper: the app turned the setting off
            with self.prevent(Switch.Changed):
                switch.value = wanted

        if onion is None:
            status.update("[dim]Tor status: unavailable[/]")
            address.update("")
            new_btn.disabled = True
            return

        own = onion.address
        key_status = getattr(onion, "stored_key_status", None)
        if key_status is None:
            key_status = (
                onion_service_mod.KEY_INVALID
                if (own is None and onion.state == onion_service_mod.ERROR)
                else (onion_service_mod.KEY_VALID if own else onion_service_mod.KEY_MISSING)
            )
        key_invalid = key_status == onion_service_mod.KEY_INVALID

        text = onion.status_text
        if onion.state == onion_service_mod.ERROR:
            text = f"[b]{escape(text)}[/]"
            if not key_invalid:
                text += "\nToggle the switch off and on to retry."
        elif onion.state == onion_service_mod.READY:
            text = f"[b]{escape(text)}[/]"
        else:
            text = escape(text)
        status.update(f"Tor status: {text}")

        if key_invalid:
            address.update("[dim]The stored onion key is invalid. Generate a new onion address.[/]")
        elif own:
            address.update(f"Your onion address:\n[b]{own}[/]")
        else:
            address.update("[dim]Your onion address will be created when you first turn Tor on.[/]")
        new_btn.disabled = (own is None and not key_invalid) or onion.state in (
            onion_service_mod.READY,
            *onion_service_mod.BUSY_STATES,
        )

    def on_switch_changed(self, event: Switch.Changed) -> None:
        """Save the new value right away (merging, so other settings are kept)"""
        event.stop()
        if event.switch.id == "check_version_switch":
            data = load_settings()
            data[SETTING_CHECK_VERSION] = event.value
            save_settings(data)
        elif event.switch.id == "use_tor_switch":
            self.app.set_use_tor(event.value)
            self._refresh()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "new_onion":

            def after_confirm(confirmed):
                if not confirmed:
                    return
                try:
                    self._onion().regenerate_key()
                except Exception as e:
                    logger.exception("Cannot regenerate the onion address")
                    self.app.query_one("#statusbar", Static).update(
                        f"Cannot create a new onion address: {escape(str(e))}"
                    )
                self._refresh()

            self.app.push_screen(
                ConfirmScreen(
                    "[b]New onion address[/]\n\nThe current address will stop working: every contact who saved it "
                    "will have to be given the new one. Continue?"
                ),
                after_confirm,
            )
            return
        self.dismiss()

    def action_close(self) -> None:
        self.dismiss()


## Tor setup helper class


class TorSetupScreen(ModalScreen):
    """Shown when "Use Tor/Onion network" is on but no tor executable exists. Offers to install it. Dismisses with
    True if Tor is now available, False if the user gave up (the switch is then turned back off)"""

    CSS = """
    TorSetupScreen {
        align: center middle;
        background: $background 60%;
    }

    #tor_dialog {
        width: 80;
        height: auto;
        max-height: 95vh;
        background: $panel;
        padding: 1 2;
    }

    #tor_dialog Static {
        margin-bottom: 1;
    }

    #tor_command {
        background: $surface;
        padding: 0 1;
    }

    #tor_result {
        color: $warning;
    }

    #tor_buttons {
        height: auto;
        align: center middle;
    }

    #tor_buttons Button {
        margin: 0 1;
    }
    """

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "cancel", show=False)]

    def __init__(self, tor_dir: str = tor_manager.TOR_DIR):
        super().__init__()
        self._tor_dir = tor_dir
        self._plan = tor_manager.get_install_plan(tor_dir)

    def compose(self) -> ComposeResult:
        plan = self._plan
        with Vertical(id="tor_dialog"):
            yield Static(
                '[b]Tor is required[/]\n\nRedoubt needs the "tor" program to reach onion contacts and to publish '
                "your onion address. "
                "It was not found on this system."
            )
            yield Static(escape(plan.description))
            yield Static(escape(plan.display), id="tor_command")
            if plan.note:
                yield Static(f"[dim]{escape(plan.note)}[/]")
            yield Static("", id="tor_result")
            with Horizontal(id="tor_buttons"):
                if plan.can_run:
                    yield Button("Install now", id="install", variant="primary")
                yield Button(
                    "Check again",
                    id="check",
                    variant="primary" if not plan.can_run else "default",
                )
                yield Button("Cancel", id="cancel")

    def _found(self) -> bool:
        return tor_manager.find_tor_binary(self._tor_dir) is not None

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        result = self.query_one("#tor_result", Static)
        if event.button.id == "cancel":
            self.dismiss(False)
        elif event.button.id == "check":
            if self._found():
                self.dismiss(True)
            else:
                result.update("Tor was still not found.")
        elif event.button.id == "install":
            try:
                with (
                    self.app.suspend()
                ):  # leave the TUI: the package manager (and sudo's password prompt) run in the user's terminal
                    print("\n=== Installing Tor (commands below, output follows) ===")
                    print("   " + self._plan.display + "\n")
                    ok = tor_manager.run_install_plan(self._plan)
                    print("\nDone." if ok else "\nThe installation did not complete.")
                    try:
                        input("Press Enter to return to Redoubt...")
                    except EOFError:
                        pass
            except SuspendNotSupported:
                result.update(
                    'This terminal cannot be suspended: run the command above yourself, then press "Check again".'
                )
                return
            if self._found():
                self.dismiss(True)
            else:
                result.update(
                    "Tor still not found after the installation. Fix the error shown in the terminal or install it "
                    'manually, then press "Check again".'
                )

    def action_cancel(self) -> None:
        self.dismiss(False)


## Version notice class


class VersionNoticeScreen(ModalScreen):
    """Startup notice. kind="update": a newer release exists. kind="regression": the installed version is newer
    than the latest release"""

    CSS = MODAL_CSS

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "close", show=False)]

    def __init__(self, local: str, remote: str, kind: str):
        super().__init__()
        self._local = local
        self._remote = remote
        self._kind = kind

    def compose(self) -> ComposeResult:
        """Compose the popup"""
        versions = f"Installed version: {self._local}\nLatest release: {self._remote}"
        if self._kind == "update":
            text = f"[b]Update available[/]\n\n{versions}\n\n{update_check.RELEASES_URL}"
        else:
            text = (
                f"[b]Possible regression[/]\n\n{versions}\n\n"
                "The installed version is newer than the latest published release: "
                "the release may have been withdrawn or rolled back, or this is a development build."
            )
        with Vertical(id="dialog"):
            yield Label(text)
            with Horizontal(id="buttons_row"):
                yield Button("Close", id="close", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss()

    def action_close(self) -> None:
        self.dismiss()


## Show card class


class ShowCardScreen(ModalScreen):
    """Personal identity card: own PubKey and fingerprint. Share out-of-band only or on a secure channel"""

    CSS = """
    ShowCardScreen {
        align: center middle;
        background: $background 60%;
    }

    #card_dialog {
        width: 70;
        height: auto;
        background: $panel;
        padding: 1 2;
    }

    #card_dialog Label {
        width: 100%;
        text-align: center;
        margin-bottom: 1;
    }

    #card_dialog Label.hint {
        color: $text-muted;
    }

    #card_buttons {
        height: auto;
        align: center middle;
        margin-top: 1;
    }
    """

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "close", show=False)]

    def __init__(self, identity, onion_address=None):
        super().__init__()
        self._identity = identity
        self._onion_address = onion_address

    def compose(self) -> ComposeResult:
        """Compose the popup: own PubKey and fingerprint, to share out-of-band or on a secure channel"""
        with Vertical(id="card_dialog"):
            yield Label("[b]Identity card[/]", id="card_title")
            yield Label(
                f"[b]Fingerprint[/] : {contact_validation.format_fingerprint(self._identity.fingerprint)}",
                id="card_fingerprint",
            )
            yield Label(
                f"[b]Public key[/]  : {proto.b64(self._identity.public_key_raw)}",
                id="card_public_key",
            )
            if self._onion_address:
                yield Label(f"[b]Onion address[/] : {self._onion_address}", id="card_onion")
            yield Label(
                "Verify the fingerprint with the contact BEFORE messaging.",
                classes="hint",
            )
            with Horizontal(id="card_buttons"):
                yield Button("Close", id="close", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Set behaviour when pressing different buttons"""
        event.stop()
        self.dismiss()

    def action_close(self) -> None:
        self.dismiss()


## Confirm revoke contact class


class ConfirmRevokeScreen(ModalScreen):
    CSS = MODAL_CSS

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "no", show=False)]

    def __init__(self, contact_name: str):
        super().__init__()
        self.revoke_name = contact_name

    def compose(self) -> ComposeResult:
        """Compose the popup"""
        with Vertical(id="dialog"):
            yield Label(
                f"[b]Revoke contact[/]\n\nRemove [b]{escape(self.revoke_name)}[/], delete all its messages "
                f"and revoke trust? You will need to add it again to chat with it."
            )
            with Horizontal(id="buttons_row"):
                # avoid highlighting the "dangerous" button
                yield Button("Yes", id="yes", classes="neutral")
                yield Button("No", id="no", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Set behaviour when pressing different buttons"""
        event.stop()
        self.dismiss(event.button.id == "yes")

    def action_no(self) -> None:
        self.dismiss(False)


## Contact list class


class RevokeButton(Button):
    """Revoke button bound to one contact"""

    def __init__(self, fingerprint: str, contact_name: str):
        super().__init__("Revoke", classes="revoke_btn")
        self.fingerprint = fingerprint
        self.contact_name = contact_name


class ContactListScreen(ModalScreen):
    CSS = """
    ContactListScreen {
        align: center middle;
        background: $background 60%;
    }

    #cl_dialog {
        width: 90%;
        max-width: 110;
        height: auto;
        max-height: 90vh;
        background: $panel;
        padding: 1 2;
    }

    #cl_title {
        width: 100%;
        text-align: center;
        margin-bottom: 1;
    }

    #cl_scroll {
        height: auto;
        max-height: 70vh;
    }

    .contact_row {
        height: auto;
        margin-bottom: 1;
        border-bottom: solid $primary-darken-2;
    }

    .contact_info {
        width: 1fr;
        height: auto;
    }

    .revoke_btn {
        width: 12;
        margin: 0 0 0 2;
    }

    #cl_buttons {
        height: auto;
        align: center middle;
        margin-top: 1;
    }
    """

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "close", show=False)]

    def __init__(self, contacts):
        super().__init__()
        self._contacts = contacts
        self._remaining = len(contacts)

    def compose(self) -> ComposeResult:
        """Compose the popup: one row per contact (name, IP, PubKey, FP) with its Revoke button"""
        with Vertical(id="cl_dialog"):
            yield Label("[b]Contact list[/]", id="cl_title")
            with VerticalScroll(id="cl_scroll"):
                if not self._contacts:
                    yield Label("No saved contacts.", id="cl_empty")
                for cid, name, ip, _port, pubkey_b64 in self._contacts:
                    shown = contact_validation.display_name(cid, name)  # onion contacts: "(On) name"
                    label = "Onion" if contact_validation.is_onion_contact_id(cid) else "IP"
                    with Horizontal(classes="contact_row"):
                        yield Static(
                            f"[b]{escape(shown)}[/]\n"
                            f"{label}: {escape(str(ip))}\n"
                            f"PubKey: {escape(pubkey_b64)}\n"
                            f"FP: {contact_validation.format_fingerprint(contact_validation.contact_fingerprint(cid))}",
                            classes="contact_info",
                        )
                        yield RevokeButton(cid, shown)
            with Horizontal(id="cl_buttons"):
                yield Button("Close", id="cl_close", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        button = event.button

        if button.id == "cl_close":
            self.dismiss()
            return

        if isinstance(button, RevokeButton):

            def after_confirm(confirmed):
                if not confirmed:
                    return
                self.app.revoke_contact(button.fingerprint)
                button.parent.remove()  # remove the contact row
                self._remaining -= 1
                if self._remaining == 0:
                    self.query_one("#cl_scroll").mount(Label("No saved contacts.", id="cl_empty"))

            self.app.push_screen(ConfirmRevokeScreen(button.contact_name), after_confirm)

    def action_close(self) -> None:
        self.dismiss()


## Add contact class


class AddContactScreen(ModalScreen):
    """Form with 4 fields (Name, IP or .onion address, PubKey, Fingerprint). Dismisses with the new contact name as
    shown in the sidebar ("(On) name" for onion contacts), or None"""

    CSS = """
    AddContactScreen {
        align: center middle;
        background: $background 60%;
    }

    #form_dialog {
        width: 70;
        height: auto;
        background: $panel;
        padding: 1 2;
    }

    #form_title {
        width: 100%;
        text-align: center;
    }

    #form_dialog Label.field {
        margin-top: 1;
        color: $text-muted;
    }

    #form_error {
        height: auto;
        margin-top: 1;
        color: $error;
    }

    #form_buttons {
        height: auto;
        align: center middle;
        margin-top: 1;
    }

    #form_buttons Button {
        margin: 0 1;
        width: 20;
    }
    """

    BINDINGS: ClassVar[list[Binding]] = [Binding("escape", "cancel", show=False)]

    FIELD_ORDER = ("add_name", "add_ip", "add_pubkey", "add_fp")

    def __init__(self, storage, identity):
        super().__init__()
        self._storage = storage
        self._identity = identity

    def compose(self) -> ComposeResult:
        """Compose the form"""
        with Vertical(id="form_dialog"):
            yield Label("[b]Add contact[/]", id="form_title")
            yield Label("Name (only visible by you)", classes="field")
            yield Input(placeholder="Name", id="add_name")
            yield Label("IP or .onion address", classes="field")
            yield Input(placeholder="IPv4 address or v3 .onion address", id="add_ip")
            yield Label("Public key (base64)", classes="field")
            yield Input(placeholder="Public key", id="add_pubkey")
            yield Label("Fingerprint (with or without spaces)", classes="field")
            yield Input(placeholder="Fingerprint", id="add_fp")
            yield Static("", id="form_error")
            with Horizontal(id="form_buttons"):
                yield Button("Add", id="form_add", variant="primary")
                yield Button("Cancel", id="form_cancel")

    def on_mount(self) -> None:
        self.query_one("#add_name", Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()  # do not leak to the app-level handler

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """Enter moves to the next field; on the last one it submits the form"""
        event.stop()  # IMPORTANT: otherwise the app-level handler would send this text as a chat message
        i = self.FIELD_ORDER.index(event.input.id)
        if i < len(self.FIELD_ORDER) - 1:
            self.query_one(f"#{self.FIELD_ORDER[i + 1]}", Input).focus()
        else:
            self.submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "form_add":
            self.submit()
        else:
            self.dismiss(None)

    def submit(self) -> None:
        """Validate (same checks as the CLI), store the contact and close"""
        error = self.query_one("#form_error", Static)
        values = [self.query_one(f"#{fid}", Input).value for fid in self.FIELD_ORDER]

        try:
            name, ip, pubkey_b64, fingerprint = contact_validation.validate_new_contact(
                self._storage, self._identity, *values
            )
        except ValueError as e:
            error.update(str(e))
            return

        cid = contact_validation.contact_id_for(fingerprint, ip)
        try:
            self._storage.add_contact(cid, name, ip, DEFAULT_PORT, pubkey_b64)
        except Exception:
            logger.exception("Cannot store new contact")
            error.update("Cannot save the contact (see log).")
            return

        self.dismiss(contact_validation.display_name(cid, name))

    def action_cancel(self) -> None:
        self.dismiss(None)


## App class


class RedoubtApp(App):
    ENABLE_COMMAND_PALETTE = False

    ## Theme collection and order
    THEMES: ClassVar[list] = [PYTHON, NORD, HELL, AMETHYST]

    THEME_ORDER: ClassVar[list[str]] = ["python", "nord", "hell", "amethyst"]

    ## CSS

    CSS = """
    Screen {
        color: $text;
    }

    #topbar {
        height: 1;
        background: $panel;
    }

    #topbar #menu_btn {
        height: 1;
        min-width: 0;
        padding: 0 2;
        border: none;
        background: $panel;
        color: $text;
    }

    #topbar #menu_btn:hover, #topbar #menu_btn:focus {
        border: none;
        background: $secondary-darken-2;
    }

    #topbar Header {
        dock: none;
        width: 1fr;
    }

    #sidebar {
        width: 35;
        border-right: tall $primary-darken-2;
        background: $background-lighten-1;
    }

    #chat_area {
        height: 1fr;
    }

    #chatlog {
        height: 1fr;
        background: $background;
        padding: 1 2;
    }

    #ghost_badge {
        display: none;
        height: 1;
        width: 100%;
        text-align: right;
        padding: 0 2;
        color: $warning;
        text-style: bold;
    }

    #msg_input {
        margin: 1 2;
        border: tall $primary-darken-1;
    }

    #input_row {
        height: auto;
    }

    #input_row #msg_input {
        width: 1fr;
    }

    #byte_counter {
        width: auto;
        margin: 1 2 1 0;
        content-align: right middle;
    }

    #statusbar {
        height: 1;
        background: $panel;
        color: $text-muted;
        padding: 0 2;
    }

    #sidebar:focus-within {
        border-right: tall $secondary;
    }

    #msg_input:focus {
        border: tall $secondary;
    }

    ListView > ListItem.--highlight {
        background: $secondary-darken-2;
        color: $text;
    }
    """

    BINDINGS: ClassVar[list[Binding]] = [  # define bindings
        Binding("ctrl+q", "request_quit", "(Q)uit", show=True),
        Binding("ctrl+l", "clear_chat", "C(L)ear chat", show=True),
        Binding("ctrl+t", "toggle_theme", "(T)heme", show=True),
        Binding("ctrl+g", "toggle_ghost", "(G)host mode", show=True),
        Binding("f2", "open_menu", "Menu", show=True),
    ]

    def __init__(self, identity, storage, network, onion=None):
        super().__init__()
        self.identity = identity
        self.storage = storage
        self.network = network
        self.onion = onion  # OnionService, or None (CLI / tests)
        self.current_contact = None
        self._items = {}
        network.on_message = self.on_message
        network.on_status = self.on_status
        network.on_statusbar_message = self.on_statusbar_message
        network.on_ack = self.on_ack

    def compose(self) -> ComposeResult:
        """Compose full UI (topbar with settings, sidebar, chat area, textbox and panels"""

        with Horizontal(id="topbar"):
            menu_btn = Button("☰ Menu", id="menu_btn")
            menu_btn.can_focus = False  # keep focus on the textbox
            yield menu_btn

            header = Header(show_clock=True, icon="")
            header.can_focus = False
            yield header

        with Horizontal():
            with Vertical(id="sidebar"):
                yield ListView(id="contacts")

            with Vertical(id="chat_area"):
                yield Static(ghost_mod.badge_text(0), id="ghost_badge")
                yield RichLog(id="chatlog", wrap=True, highlight=False, markup=True)

                with Horizontal(id="input_row"):
                    yield Input(placeholder="Write a message...", id="msg_input")
                    yield Static(f"0/{proto.MAX_MESSAGE_BYTES}", id="byte_counter")

                yield Static("", id="statusbar")

    def on_mount(self):
        """Textual function. Things to load on mount"""

        for theme in self.THEMES:
            self.register_theme(theme)

        saved = load_settings().get("theme")
        self.theme = saved if saved in self.THEME_ORDER else "python"
        self.update_theme_indicator()

        self.reload_contacts()
        self._restore_ghost_modes()
        self.update_ghost_badge()
        self.title = "Redoubt"
        self.query_one("#msg_input").focus()

        if load_settings().get(SETTING_CHECK_VERSION) is True:  # opt-in only (off by default)
            self.run_worker(self._check_version_worker, thread=True, exit_on_error=False)

        if (
            load_settings().get(SETTING_USE_TOR) is True
        ):  # opt-in only (off by default): nothing Tor-related runs otherwise
            self.start_onion()

    ## Command actions

    def action_toggle_theme(self):
        """Textual action to toggle theme (cycles) | ctrl+T"""
        # Dynamically change theme
        i = self.THEME_ORDER.index(self.theme)
        self.theme = self.THEME_ORDER[(i + 1) % len(self.THEME_ORDER)]

        settings = load_settings()  # merge: other keys must survive
        settings["theme"] = self.theme
        save_settings(settings)

        self.update_theme_indicator()

        for item in self._items.values():  # update label
            item.query_one("#contact_text", Label).update(item.format_label())

        if self.current_contact:  # update render history
            self.render_history(self.current_contact)

        if self.is_running:  # warning color depends on the active theme
            self.update_byte_counter(self.query_one("#msg_input", Input).value)

    def action_clear_chat(self):
        """Textual action to clear chat history | ctrl+L"""
        if not self.current_contact:
            return
        self.push_screen(ConfirmClearScreen(), self.clear_chat_confirmed)

    def action_toggle_ghost(self):
        """Cycle Ghost mode intervals OFF -> 10s -> 5s -> 2s -> 1s (per-contact) | ctrl+G"""
        if not self.current_contact:
            self.query_one("#statusbar", Static).update("Select a contact to toggle Ghost mode")
            return
        contact_id = self.current_contact
        interval = ghost_mod.next_interval(self.storage.get_ghost_interval(contact_id))
        self.storage.set_ghost_interval(contact_id, interval)
        self._sync_network_ghost(contact_id, interval)
        self.update_ghost_badge()
        state = f"{interval:g}s" if interval else "off"
        self.query_one("#statusbar", Static).update(f"[dim]Ghost mode {state} for this contact[/]")

    def _sync_network_ghost(self, contact_id: str, interval):
        """Tell the network layer to schedule Ghost traffic for a contact (no-op with test doubles)"""
        setter = getattr(self.network, "set_ghost_interval", None)
        if callable(setter):
            try:
                setter(contact_id, interval)
            except Exception:
                logger.exception(f"network.set_ghost_interval failed for {contact_id[:16]}...")

    def _restore_ghost_modes(self):
        """Re-enable persisted per-contact Ghost modes after an app restart"""
        lister = getattr(self.storage, "list_ghost_contacts", None)
        if not callable(lister):
            return
        try:
            enabled_contacts = lister()
        except Exception:
            logger.exception("Cannot read persisted Ghost modes")
            return
        for contact_id in enabled_contacts:
            interval = self.storage.get_ghost_interval(contact_id)
            if interval > 0 and self.storage.get_contact(contact_id) is not None:
                self._sync_network_ghost(contact_id, interval)

    def update_ghost_badge(self):
        """Show the Ghost mode badge with the active interval for the open contact only"""
        badge = self.query_one("#ghost_badge", Static)
        interval = self.storage.get_ghost_interval(self.current_contact) if self.current_contact is not None else 0
        if interval > 0:
            badge.update(ghost_mod.badge_text(interval))
            badge.styles.display = "block"
        else:
            badge.styles.display = "none"

    def action_request_quit(self):
        """Textual action to quit the app | ctrl+Q"""
        self.push_screen(ConfirmQuitScreen(), self.quit_confirmed)

    def action_open_menu(self):
        """Textual action to open the menu dropdown | F2 or click on the top-left button"""
        if len(self.screen_stack) > 1:  # a popup is already open
            return
        self.push_screen(MenuScreen(), self.menu_chosen)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Top-left menu button"""
        if event.button.id == "menu_btn":
            event.stop()
            self.action_open_menu()

    ## Menu

    def menu_chosen(self, choice):
        """Open the screen related to the chosen dropdown option"""
        if choice == "about":
            self.push_screen(AboutScreen())
        elif choice == "show_card":
            self.push_screen(
                ShowCardScreen(
                    self.identity,
                    self.onion.address if self.onion is not None else None,
                )
            )
        elif choice == "contacts":
            self.push_screen(ContactListScreen(self.storage.list_contacts()))
        elif choice == "add":
            self.push_screen(AddContactScreen(self.storage, self.identity), self.contact_added)
        elif choice == "settings":
            self.push_screen(SettingsScreen())

    def contact_added(self, name):
        """Add-contact form closed: if a contact was added (name as shown in the sidebar), refresh it"""
        if not name:
            return
        self.reload_contacts()
        note = ""
        if name.startswith(contact_validation.ONION_NAME_PREFIX) and not (
            self.onion is not None and self.onion.state == onion_service_mod.READY
        ):
            note = ' [dim](Tor is off: turn on "Use Tor/Onion network" in Settings to reach it)[/]'
        self.query_one("#statusbar", Static).update(f"Contact {escape(name)} added{note}")

    def revoke_contact(self, fingerprint):
        """Revoke a contact: delete it (with messages/outbox), then kill its live session and in-RAM ratchet state"""
        contact = self.storage.get_contact(fingerprint)
        name = contact_validation.display_name(fingerprint, contact[1]) if contact else fingerprint[:16]

        # 1. database first: from now on no handshake can succeed for this contact
        self.storage.delete_contact(fingerprint)

        # 2. network side: close session, wipe ratchet, forget pending state
        drop = getattr(self.network, "drop_contact", None)
        if callable(drop):
            try:
                drop(fingerprint)
            except Exception:
                logger.exception("network.drop_contact failed")
        else:
            logger.warning("network.drop_contact() not available: live session (if any) stays open until restart")

        # 2b. delete again: removes anything stored by in-flight threads between step 1 and step 2
        self.storage.delete_contact(fingerprint)

        # 3. update UI
        if self.current_contact == fingerprint:
            self.current_contact = None
            self.query_one("#chatlog", RichLog).clear()
        self.reload_contacts()
        self.update_ghost_badge()
        self.query_one("#statusbar", Static).update(f"Contact {escape(name)} revoked")

    ## Tor / onion

    def set_use_tor(self, enabled: bool):
        """The "Use Tor/Onion network" switch: save it, then turn the onion side on/off in a worker thread"""
        settings = load_settings()
        settings[SETTING_USE_TOR] = enabled
        save_settings(settings)
        if self.onion is None:
            return
        if enabled:
            self.start_onion()
        else:
            self.run_worker(self._disable_onion_worker, thread=True, exit_on_error=False)

    def start_onion(self):
        """Turn the onion side on (Tor start + bootstrap take a while: worker thread).
        No-op if already running or no service"""
        if self.onion is None or self.onion.busy or self.onion.state == onion_service_mod.READY:
            return
        self.run_worker(self._enable_onion_worker, thread=True, exit_on_error=False)

    def _enable_onion_worker(self):
        try:
            self.onion.enable()
        except Exception:  # an exception escaping a worker would close the app
            logger.exception("Onion enable failed")
        try:
            self.call_from_thread(self._onion_enable_done)
        except RuntimeError:
            logger.debug("App closed before the onion setup finished")

    def _onion_enable_done(self):
        """UI thread: report the outcome (and offer the Tor install helper if tor is missing)"""
        if not self.is_running:
            return
        statusbar = self.query_one("#statusbar", Static)
        if self.onion.state == onion_service_mod.READY:
            statusbar.update(f"[dim]Tor/Onion network on: {self.onion.address}[/]")
        elif self.onion.state == onion_service_mod.NEED_INSTALL:
            if not any(isinstance(scr, TorSetupScreen) for scr in self.screen_stack):
                self.push_screen(TorSetupScreen(), self.tor_setup_done)
        elif self.onion.state == onion_service_mod.ERROR:
            statusbar.update(f"[dim]Tor/Onion network failed: {escape(self.onion.message)}[/]")

    def tor_setup_done(self, installed):
        """Install helper closed: retry if Tor is now there, otherwise turn the switch back off"""
        if installed:
            self.start_onion()
            return
        settings = load_settings()
        settings[SETTING_USE_TOR] = False
        save_settings(settings)
        self.run_worker(self._disable_onion_worker, thread=True, exit_on_error=False)

    def _disable_onion_worker(self):
        try:
            self.onion.disable()
        except Exception:
            logger.exception("Onion disable failed")
        try:
            self.call_from_thread(self._onion_disable_done)
        except RuntimeError:
            logger.debug("App closed before the onion shutdown finished")

    def _onion_disable_done(self):
        if not self.is_running:
            return
        self.query_one("#statusbar", Static).update("[dim]Tor/Onion network off[/]")
        # The switch may have been turned back on while the disable worker was pending/running:
        # reconcile the desired state with the actual one so Tor does not stay off.
        if (
            self.onion is not None
            and load_settings().get(SETTING_USE_TOR) is True
            and not self.onion.busy
            and self.onion.state != onion_service_mod.READY
        ):
            self.start_onion()

    ## Version check

    def _check_version_worker(self):
        """Worker thread (blocking network call). Hands the result to the UI thread (None = check failed)"""
        try:
            remote = update_check.fetch_latest_version()
        except Exception as e:  # noqa: BLE001 - worker boundary: log instead of crashing the app
            logger.warning(f"Version check failed: {e}")
            remote = None

        try:
            self.call_from_thread(self._version_check_done, remote)
        except RuntimeError:
            logger.debug("App closed before the version check finished")

    def _version_check_done(self, remote):
        """UI thread: popup only if the remote and local versions differ"""
        if not self.is_running:
            return

        try:
            kind = update_check.classify(__version__, remote) if remote else "failed"
        except update_check.UpdateCheckError as e:
            logger.warning(f"Version check failed: {e}")
            kind = "failed"

        statusbar = self.query_one("#statusbar", Static)
        if kind is None:  # same version: nothing to say
            return
        if kind == "failed":
            statusbar.update("[dim]Version check failed (offline or GitHub unreachable)[/]")
            return
        if len(self.screen_stack) > 1:  # another popup is open: do not interrupt it
            statusbar.update(f"[dim]Version check: latest release is {remote}, installed {__version__}[/]")
            return
        self.push_screen(VersionNoticeScreen(__version__, remote, kind))

    ## Theme

    def update_theme_indicator(self):
        """Update theme indicator on the top panel"""
        self.sub_title = self.theme.capitalize()

    ## Popup -> confirmed

    def quit_confirmed(self, confirmed):
        """Confirmed quitting status, save settings and exit"""
        if confirmed:
            settings = load_settings()  # merge: other keys (e.g. check_version_at_launch) must survive
            settings["theme"] = self.theme
            save_settings(settings)
            self.exit()

    def clear_chat_confirmed(self, confirmed):
        """Confirmed clearing, clear history for current contact"""
        if not confirmed:
            return

        # Clear all messages AND the outbox (messages never acknowledged will not be sent), stop their retransmissions
        clear = getattr(self.network, "clear_chat", None)
        if callable(clear):
            try:
                clear(self.current_contact)
            except Exception:
                logger.exception("network.clear_chat failed, clearing storage only")
                self.storage.clear_history(self.current_contact)
        else:
            self.storage.clear_history(self.current_contact)

        # Clear UI
        item = self._items.get(self.current_contact)
        if item:
            item.preview = ""
            item.preview_time = ""
            item.set_unread_count(0)
        self.render_history(self.current_contact)

    ## Contacts

    def reload_contacts(self):
        """Reload contacts on sidebar"""
        lv = self.query_one("#contacts", ListView)
        old_status = {fp: item.status for fp, item in self._items.items()}  # reload must not reset online dots
        lv.clear()
        self._items.clear()

        for (
            row
        ) in self.storage.list_contacts():  # for every contact, reload last message, label, preview and ContactItem
            fp, name = row[0:2]
            name = contact_validation.display_name(fp, name)  # onion contacts: "(On) name"
            last = self.storage.get_last_message(fp)
            preview = ""
            preview_time = ""
            if last:  # if there is a last message
                preview = last["text"]
                preview_time = datetime.fromtimestamp(last["timestamp"] / 1000).strftime("%H:%M")

            unread_count = self.storage.count_unread_messages(fp)

            item = ContactItem(
                fp,
                name,
                status=old_status.get(fp, "offline"),
                preview=preview,
                preview_time=preview_time,
                unread_count=unread_count,
            )

            self._items[fp] = item
            lv.append(item)

        if self.current_contact in self._items:
            self.call_after_refresh(self.restore_selection)
        elif self.current_contact is not None:  # selected contact disappeared (e.g. revoked elsewhere)
            self.current_contact = None
            self.query_one("#chatlog", RichLog).clear()
        if self.is_running:
            self.update_ghost_badge()

    def restore_selection(self):
        """Re-highlight the open chat in the sidebar after a reload"""
        if self.current_contact in self._items:
            lv = self.query_one("#contacts", ListView)
            lv.index = list(self._items).index(self.current_contact)

    def on_list_view_selected(self, event: ListView.Selected):
        """To call when a contact is selected. Updates current contact, marks all messages as read and focuses on
        textbox"""
        item = event.item
        if not isinstance(item, ContactItem):
            return

        # Update current contact
        self.current_contact = item.fingerprint

        # Mark all messages as read
        self.storage.mark_messages_as_read(item.fingerprint)

        item.set_unread_count(0)
        self.render_history(item.fingerprint)
        self.update_ghost_badge()

        # Focus on textbox
        self.query_one("#msg_input").focus()

    def update_preview(self, fingerprint, text, timestamp=None, unread_count=None):
        """Update contact preview (text, timestamp, unread count)"""
        item = self._items.get(fingerprint)
        if item:  # if the contact is in the sidebar
            item.preview = text
            if timestamp:  # if the message has a timestamp
                item.preview_time = datetime.fromtimestamp(timestamp / 1000).strftime("%H:%M")
            else:  # default to now
                item.preview_time = datetime.now().strftime("%H:%M")

            if unread_count is not None:  # update unread count
                item.unread_count = unread_count

            item.query_one("#contact_text", Label).update(item.format_label())

    ## Chat

    def render_history(self, fingerprint):
        """Render history for a specific contact"""
        log = self.query_one("#chatlog", RichLog)
        log.clear()

        item = self._items.get(fingerprint)
        if item is None:  # contact vanished from storage/sidebar: keep an empty log
            return

        # Get contact item, name and history
        history = self.storage.get_history(fingerprint)
        name = item.contact_name

        # Set colors
        primary = self.current_theme.primary
        secondary = self.current_theme.secondary

        # Set title and subtitle (name escaped: it is user-provided and the RichLog interprets markup)
        safe_name = escape(name)
        title = f"Chat with {safe_name}"
        subtitle = "End-to-End encrypted"

        # Center title and subtitle
        width = self.query_one("#chatlog").size.width
        title_padding = max(0, (width - len(title)) // 2)
        subtitle_padding = max(0, (width - len(subtitle)) // 2)
        log.write(
            " " * title_padding
            + f"[bold]Chat with [bold {secondary}]{safe_name}[/][/]\n"
            + " " * subtitle_padding
            + f"[dim]{subtitle}[/]\n"
        )

        # Keep track of all already-rendered messages (identified by their IDs)
        rendered_ids = set()

        # Outgoing messages still awaiting a MESSAGE_ACK (not yet confirmed received)
        pending_ids = self.storage.get_pending_ids(fingerprint)

        for m in history:
            if m["id"] in rendered_ids:
                continue
            rendered_ids.add(m["id"])

            ts = datetime.fromtimestamp(m["timestamp"] / 1000).strftime("%H:%M")
            if m["direction"] == "out":  # show message as "You: ..."
                if m["id"] in pending_ids:  # not yet ACKed: render dimmed
                    log.write(f"[dim][{ts}] You: {escape(m['text'])}[/]")
                else:
                    log.write(f"[dim][{ts}][/] [bold {primary}]You:[/] {escape(m['text'])}")
            else:  # show message as "THEIR_NAME: ..."
                log.write(f"[dim][{ts}][/] [bold {secondary}]{escape(name)}[/]: {escape(m['text'])}")

    ## Textbox

    def on_input_changed(self, event: Input.Changed) -> None:
        """Update when text input changes (only byte counter as for now)"""
        if event.input.id != "msg_input":
            return
        self.update_byte_counter(event.value)

    def update_byte_counter(self, text: str):
        """Update byte counter and the allowed maximum"""
        n = len(text.encode("utf-8"))
        warning_color = self.current_theme.warning
        label = f"{n}/{proto.MAX_MESSAGE_BYTES}"

        if n > BYTE_COUNTER_WARNING_THRESHOLD:  # approaching max bytes
            self.query_one("#byte_counter", Static).update(f"[bold {warning_color}]{label}[/]")
        else:  # not close
            self.query_one("#byte_counter", Static).update(f"[dim]{label}[/]")

    def on_input_submitted(self, event: Input.Submitted):
        """Defines app behavior on submitted input (with Enter)"""
        if not self.current_contact or not event.value.strip():  # no contact selected, no one to send to
            return

        text = event.value.strip()
        byte_len = len(text.encode("utf-8"))
        if byte_len > proto.MAX_MESSAGE_BYTES:  # if exceedes max bytes, warn and do not send
            self.query_one("#statusbar", Static).update("⚠️ The message is too long. Divide into smaller messages")
            return

        # Get timestamp and random message ID
        timestamp_ms = proto.now_ms()
        msg_id = proto.new_message_id()

        # Store the history row and enqueue the outbox entry atomically
        try:
            self.storage.enqueue_outgoing_message(msg_id, self.current_contact, timestamp_ms, text)
        except Exception:
            logger.exception(f"Cannot store outgoing message {msg_id}")
            self.query_one("#statusbar", Static).update("⚠️ Cannot send message: storage error (see log)")
            return

        # Start delivery. The row is already persisted and queued, so even if this
        # fails the message stays pending and the UI must still reflect it.
        try:
            self.network.send_text(self.current_contact, text, msg_id=msg_id)
        except Exception:
            logger.exception(f"Cannot start sending message {msg_id}")
            self.query_one("#statusbar", Static).update(
                "⚠️ Cannot send message now: it stays pending and will be retried"
            )

        # Update UI (preview and history)
        self.update_preview(self.current_contact, text, timestamp_ms)
        self.render_history(self.current_contact)

        event.input.value = ""

    ## Network callbacks

    def on_message(self, fingerprint, text, timestamp_ms):
        """Define callback for a network contact message update"""
        try:
            self.call_from_thread(self.on_message_ui, fingerprint, text, timestamp_ms)
        except RuntimeError:
            logger.exception("RuntimeError: on_message")

    def on_message_ui(self, fingerprint, text, timestamp_ms):
        """Define behaviour for a network contact message update"""
        if not self.is_running:
            return

        # Get contact item and if it is the current contact
        item = self._items.get(fingerprint)
        is_current = fingerprint == self.current_contact

        new_count = 0
        if is_current:  # if current contact, mark as read and render history
            self.storage.mark_messages_as_read(fingerprint)
            self.render_history(fingerprint)
            if item:
                item.set_unread_count(0)
        else:  # if off-focus, store as unread
            if item:
                new_count = self.storage.count_unread_messages(fingerprint)
                item.set_unread_count(new_count)

        if item:  # if the item exists, set peer as online
            item.set_status("online")

        # Update contact preview on the sidebar
        self.update_preview(
            fingerprint,
            text,
            timestamp_ms,
            unread_count=new_count if not is_current else 0,
        )

    def on_status(self, fingerprint, status):
        """Define callback for a network contact status update"""
        try:
            self.call_from_thread(self.on_status_ui, fingerprint, status)
        except RuntimeError:
            logger.exception("RuntimeError: on_status")

    def on_status_ui(self, fingerprint, status):
        """Define behaviour for a network contact status update"""
        if not self.is_running:
            return

        # Get contact item
        item = self._items.get(fingerprint)

        if item and status in (
            "online",
            "offline",
        ):  # if item exists and in legal states
            item.set_status(status)

    def on_ack(self, fingerprint, msg_id):
        """Define callback for a network message ACK update"""
        try:
            self.call_from_thread(self.on_ack_ui, fingerprint, msg_id)
        except RuntimeError:
            logger.exception("RuntimeError: on_ack")

    def on_ack_ui(self, fingerprint, msg_id):
        """Define behaviour for a network message ACK update: un-dim the message if its chat is open"""
        if not self.is_running:
            return

        if fingerprint == self.current_contact:  # only re-render if that chat is currently open
            self.render_history(fingerprint)

    def on_statusbar_message(self, fingerprint, message):
        """Define callback for a network status message update"""
        try:
            self.call_from_thread(self.on_statusbar_message_ui, fingerprint, message)
        except RuntimeError:
            logger.exception("RuntimeError: on_statusbar_message")

    def on_statusbar_message_ui(self, fingerprint, message):
        """Define behaviour for a network status message update"""
        if not self.is_running:
            return

        ts = datetime.now().strftime("%H:%M:%S")

        tag = contact_validation.ONION_NAME_PREFIX if contact_validation.is_onion_contact_id(fingerprint) else ""
        self.query_one("#statusbar", Static).update(f"[{ts}] {tag}{fingerprint[:16]}... [dim]{escape(message)}[/]")
