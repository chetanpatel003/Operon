"""The web lane (UIX-B): Oculiz's own browser window, driven by code. Importing this package never imports
Playwright; it is loaded when a window is opened (window.Window.open)."""

from .driver import WebDriver
from .install import BrowserStatus, browser_status, ensure_browser
from .launch import BrowserMissing, installed_browser, known_browsers
from .window import ProfilePathError, Window

__all__ = ["WebDriver", "Window", "BrowserMissing", "ProfilePathError", "BrowserStatus", "browser_status",
           "ensure_browser", "installed_browser", "known_browsers"]
