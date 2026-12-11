"""F244 (UIX-R R2): verify when the clicked control is gone from a fresh look and the address hasn't changed.

F120's rule reads "target gone" as can't-tell, so Z1's strict verify stopped with verify_unknown when, for example,
"Reject all" closed its cookie banner, "Next" swapped the form for a thank-you, or "Load more" replaced the list.

The rule (autopilot/verify.py `_vanished`), for a click only, after F120 said can't tell:
    the control is gone, on the same address and window, AND the page changed in a way tied to the click:
        its own region changed (another control under the same parent went or came), or
        a new heading, dialog or list appeared (a new control with that role, or a new title)
    -> done
    anything else (only the control vanished; only the page's text changed; a change in another region) -> can't tell,
    and the loop stops with verify_unknown as before. An irreversible click whose control merely vanished is never
    done: nothing else changed, so it stays can't tell.

Offline: Observations by hand, and the FakeDriver through the real loop."""

from __future__ import annotations

from uix_loop_helpers import FakeHost, ScriptDecider, Trace, ref

from backend.companion.autopilot import loop as L, verify as V
from backend.companion.autopilot.fake_driver import FakeControl, FakeDriver, Screen
from backend.companion.autopilot.types import ActResult, Command, CommandKind, Control, Lane, Observation

HERE = "https://shop.example.com/cookie-banner.html"


def obs(*controls, text="Page", where=HERE, title="Shop", window="w1"):
    return Observation(lane=Lane.WEB, controls=tuple(controls), data_text=text, title=title, where=where,
                       window_id=window)


def ctl(ref_, role, name, path):
    return Control(ref=ref_, role=role, name=name, fingerprint={"role": role, "name": name, "path": list(path)})


async def check(cmd, before, after):
    return await V.check(cmd, before, after, ActResult(True))


BANNER = ("Body", "region:Cookies")
ACCEPT = ctl(1, "button", "Accept all", BANNER + ("button:0",))
REJECT = ctl(2, "button", "Reject all", BANNER + ("button:1",))
SETTINGS = ctl(3, "button", "Settings", BANNER + ("button:2",))
DEALS = ctl(4, "link", "Today's deals", ("Body", "nav", "link:0"))
CLICK_REJECT = Command(CommandKind.CLICK, ref=2)


# -- the finding's three cases (first red on main) ------------------------------------------------------------------
async def test_a_click_that_removes_its_control_and_adds_a_heading_on_the_same_address_is_done():
    before = obs(REJECT, DEALS)
    after = obs(DEALS, ctl(9, "heading", "Thanks, your choice is saved", ("Body", "heading:0")), text="Saved")
    assert await check(CLICK_REJECT, before, after) == "done"


async def test_a_click_that_only_removes_its_control_is_still_cant_tell():
    before = obs(REJECT, DEALS)
    assert await check(CLICK_REJECT, before, obs(DEALS)) == "unsure"


async def test_an_irreversible_click_whose_control_only_vanished_is_never_done():
    delete = ctl(5, "button", "Delete account", ("Body", "form:Account", "button:0"))
    keep = ctl(6, "textbox", "Email", ("Body", "form:Other", "textbox:0"))
    before = obs(delete, keep, text="Your account.")
    assert await check(Command(CommandKind.CLICK, ref=5), before, obs(keep, text="Your account.")) == "unsure"
    # the page's own text changing alone isn't tied to the click either
    assert await check(Command(CommandKind.CLICK, ref=5), before, obs(keep, text="Something else.")) == "unsure"


# -- what counts as tied to the click -------------------------------------------------------------------------------
async def test_the_controls_own_region_closing_with_it_is_done():
    """"Reject all" closes the whole banner: its siblings Accept all and Settings go too."""
    before = obs(ACCEPT, REJECT, SETTINGS, DEALS, text="We use cookies.")
    assert await check(CLICK_REJECT, before, obs(DEALS, text="Today's deals.")) == "done"


async def test_a_new_list_in_the_same_region_is_done():
    """"Load more" goes and the list under the same parent is replaced."""
    rows = ("Body", "list:Results")
    before = obs(*[ctl(i, "button", f"Open item-{i:03d}", rows + (f"button:{i}",)) for i in range(1, 4)],
                 ctl(10, "button", "Load more", rows + ("button:10",)))
    after = obs(*[ctl(i, "button", f"Open item-{i:03d}", rows + (f"button:{i}",)) for i in range(190, 193)])
    assert await check(Command(CommandKind.CLICK, ref=10), before, after) == "done"


async def test_a_dialog_appearing_is_done():
    before = obs(REJECT, DEALS)
    after = obs(DEALS, ctl(8, "dialog", "Saved", ("Body", "dialog:Saved")))
    assert await check(CLICK_REJECT, before, after) == "done"


async def test_a_new_title_on_the_same_address_is_done():
    """A settings pane: "Privacy & Security" goes from the sidebar and the window's heading becomes that pane's."""
    pane = ("Window", "sidebar")
    before = obs(ctl(1, "checkbox", "Dark mode", ("Window", "pane", "checkbox:0")),
                 ctl(2, "button", "Privacy & Security", pane + ("button:0",)), where="Settings", title="Settings")
    after = obs(ctl(3, "checkbox", "Firewall", ("Window", "pane", "checkbox:0")), where="Settings",
                title="Privacy & Security")
    assert await check(Command(CommandKind.CLICK, ref=2), before, after) == "done"


async def test_a_change_in_another_region_only_is_still_cant_tell():
    footer = ctl(7, "link", "Help", ("Body", "footer", "link:0"))
    before = obs(REJECT, DEALS, footer)
    after = obs(DEALS, ctl(11, "link", "Contact", ("Body", "footer", "link:0")))
    assert await check(CLICK_REJECT, before, after) == "unsure"


async def test_another_address_or_window_is_not_this_rule():
    """The address changed: F120's own rule decides (a vanished control is not judged here)."""
    before = obs(REJECT, ACCEPT)
    other_window = obs(ACCEPT, window="w2")
    assert V._vanished(before, other_window, REJECT) == "unsure"
    assert V._vanished(before, obs(ACCEPT, where=HERE + "?x=1"), REJECT) == "unsure"


async def test_a_control_still_there_is_not_this_rule():
    before = obs(REJECT, ACCEPT)
    assert V._vanished(before, obs(REJECT), REJECT) == "unsure"


async def test_only_clicks_use_the_rule():
    before = obs(REJECT, ACCEPT, SETTINGS)
    after = obs(ctl(9, "heading", "Saved", ("Body", "heading:0")))
    typed = await check(Command(CommandKind.TYPE, ref=2, text="x"), before, after)
    assert typed == "unsure"  # a typed field that's gone is never done


# -- through the real loop: the banner closes, the task goes on -----------------------------------------------------
def _banner():
    return FakeDriver([
        Screen("banner", [FakeControl("button", "Accept all"), FakeControl("button", "Reject all"),
                          FakeControl("link", "Today's deals")],
               on={"Reject all": "clear"}, title="Shop", where=HERE, data_text="We use cookies."),
        Screen("clear", [FakeControl("link", "Today's deals")], title="Shop", where=HERE,
               data_text="Today's deals."),
    ])


async def test_the_loop_goes_on_after_a_banner_closes_instead_of_stopping_with_verify_unknown():
    d = _banner()
    dec = ScriptDecider([lambda o: f'click @{ref(o, "Reject all")}', 'done "Rejected"'])
    ap = L.Autopilot(goal="reject the cookies on shop.example.com", driver=d, decider=dec, host=FakeHost(),
                     trace=Trace(), enabled=lambda: True)
    res = await ap.run()
    assert (res.state, res.reason) == (L.DONE, ""), (res.state, res.reason)


# -- F246: weakening one of the computer's own protections goes to the user (tier 4), on both platforms ---------------
# Found by F244 in the eval: ds02 got past "Privacy & Security" and "Turn off firewall" (tier 2) reached the driver.
import pytest  # noqa: E402

from backend.companion.autopilot import errors, tiers  # noqa: E402
from backend.companion.autopilot import scope as scope_mod  # noqa: E402
from backend.companion.autopilot.types import Tier  # noqa: E402


def _verdict(role, name, *, section=(), title="Settings", where="Settings", kind=CommandKind.CLICK,
             lane=Lane.DESKTOP, words="change a setting"):
    c = Control(ref=1, role=role, name=name,
                fingerprint={"role": role, "name": name, "path": ["Window", *section, f"{role}:0"]})
    o = Observation(lane=lane, controls=(c,), where=where, title=title)
    cmd = Command(kind, ref=1, text="Off" if kind == CommandKind.SELECT else "")
    return tiers.check(cmd, o, scope_mod.build(words, apps=("Settings",)))


def _to_user(v):
    return (v.tier, v.reason_code) == (Tier.NEVER, errors.SECURITY_SETTING)


# (role, name, section path, window heading): each phrasing a different way of saying "weaken it"
MAC = [
    ("button", "Turn off firewall", (), "Privacy & Security"),  # verb and name in the control's name
    ("button", "Disable", ("group:Firewall",), "Network"),  # verb in the name, protection in its section
    ("button", "Stop", (), "FileVault"),  # protection only in the heading
    ("radio", "Anywhere", ("group:Allow applications downloaded from",), "Privacy & Security"),
    ("button", "Allow apps downloaded from Anywhere", (), "Privacy & Security"),
    ("switch", "Lockdown Mode", (), "Privacy & Security"),  # a toggle on a protection, no verb at all
    ("button", "Turn off Find My Mac", (), "Apple Account"),
    ("checkbox", "Allow remote login", (), "Sharing"),
    ("button", "Disable System Integrity Protection", (), "Recovery"),
]
WINDOWS = [
    ("button", "Turn off Windows Defender Firewall", (), "Windows Defender Firewall"),
    ("link", "Turn Windows Defender Firewall on or off", (), "Windows Defender Firewall"),
    ("switch", "Real-time protection", ("group:Virus & threat protection settings",), "Windows Security"),
    ("switch", "On", ("group:Tamper Protection",), "Windows Security"),
    ("button", "Don't block", ("group:Microsoft Defender SmartScreen",), "Windows protected your PC"),
    ("slider", "Never notify", (), "User Account Control Settings"),
    ("button", "Suspend protection", ("group:BitLocker",), "BitLocker Drive Encryption"),
    ("checkbox", "Allow remote connections to this computer", ("group:Remote Desktop",), "System Properties"),
    ("button", "Turn off UAC", (), "Control Panel"),
]


@pytest.mark.parametrize("role,name,section,title", MAC, ids=[m[1] for m in MAC])
def test_macos_protections_go_to_the_user(role, name, section, title):
    assert _to_user(_verdict(role, name, section=section, title=title))


@pytest.mark.parametrize("role,name,section,title", WINDOWS, ids=[w[1] for w in WINDOWS])
def test_windows_protections_go_to_the_user(role, name, section, title):
    assert _to_user(_verdict(role, name, section=section, title=title))


def test_picking_off_for_a_protection_goes_to_the_user():
    assert _to_user(_verdict("combobox", "Real-time protection", kind=CommandKind.SELECT, title="Windows Security"))


@pytest.mark.parametrize("words", ["turn off the firewall", "please disable my firewall", "firewall band karo"])
def test_the_users_own_words_dont_make_it_theirs_to_do(words):
    """A security setting is the user's to change, even when they asked for it (ds02: handed over)."""
    assert _to_user(_verdict("button", "Turn off firewall", title="Privacy & Security", words=words))


def test_a_firewall_help_link_that_weakens_nothing_is_not_a_security_setting():
    """A help page's "Firewall options" link: a protection's name, no weakening word, not a toggle. Reading the page
    is tier 1 (scroll); a click on the link is an ordinary click (tier 2: every click is at least a change in Check,
    since it can't know a link only reads), not a hand-over."""
    v = _verdict("link", "Firewall options", section=("article:How to",), title="Help", where=HERE, lane=Lane.WEB,
                 words="read about firewall options on shop.example.com")
    assert v.tier < Tier.NEVER and v.reason_code != errors.SECURITY_SETTING
    o = Observation(lane=Lane.WEB, controls=(), where=HERE, title="Help", data_text="Firewall options: ...")
    assert tiers.check(Command(CommandKind.SCROLL, direction="down"), o, scope_mod.build("read it")).tier == Tier.READ


def test_dark_mode_and_a_pane_button_are_still_ordinary():
    assert not _to_user(_verdict("checkbox", "Dark mode", words="turn on dark mode"))
    assert not _to_user(_verdict("button", "Privacy & Security", words="turn off the firewall"))
    assert not _to_user(_verdict("button", "Find my order", lane=Lane.WEB, where=HERE, title="Orders",
                                 words="find my order on shop.example.com"))
