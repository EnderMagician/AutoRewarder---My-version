"""Edge WebDriver setup for per-account profiles."""

from selenium import webdriver
from selenium.common.exceptions import InvalidSessionIdException
from selenium.webdriver.edge.options import Options

from ..errors import short_error

# Single shared page-load timeout (seconds) for driver setup, searches, and tasks.
DEFAULT_PAGE_LOAD_TIMEOUT = 60


def _fail_fast_once_closed(driver):
    """
    Make calls to a closed browser fail at once.

    Selenium keeps trying to reach the ended driver program, about 16 seconds
    per call on Windows, so a stopped run would take far too long to end.
    """
    send = driver.execute

    def execute(*args, **kwargs):
        if driver.service.process.poll() is not None:
            raise InvalidSessionIdException("The browser was closed.")
        return send(*args, **kwargs)

    driver.execute = execute


class DriverManager:
    """
    Manages the Selenium WebDriver for MS Edge.

    Each DriverManager instance is bound to a specific Edge --user-data-dir
    (i.e. one account). Switching account = rebuilding this manager with a
    different profile_path.
    """

    def __init__(self, profile_path=None, hide_browser=False, logger=None):
        """
        Args:
            profile_path (str | None): Absolute path to the Selenium --user-data-dir
                directory. None when no account is selected (empty state). In that
                case setup_driver will raise, since there is nothing to launch.
            hide_browser (bool): Whether to run the browser in headless mode.
            logger (callable | None): Optional logging function.
        """
        self.profile_path = profile_path
        self.hide_browser = hide_browser
        self.logger = logger

    # Safari on an iOS 26 iPhone, so Microsoft Rewards credits the searches
    # as mobile. From iOS 26 on, Safari freezes the OS token at 18_6 and only
    # `Version/` tracks the real release, so "iPhone OS 26_0" would itself
    # look wrong. This is the string iOS 26.0 shipped with.
    MOBILE_USER_AGENT = (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 "
        "Mobile/15E148 Safari/604.1"
    )
    # CSS viewport of a 6.1" iPhone (15 / 16) at 3x. The old 412x915 is an
    # Android size that no iPhone has.
    MOBILE_VIEWPORT = (393, 852)
    MOBILE_WINDOW_SIZE = f"{MOBILE_VIEWPORT[0]},{MOBILE_VIEWPORT[1]}"
    DESKTOP_WINDOW_SIZE = "1920,1080"

    def setup_driver(self, headless=None, disable_identity=False, mobile=False):
        """
        Set up the Selenium WebDriver for MS Edge using this manager's profile.

        Args:
            headless: Headless override. Falls back to self.hide_browser.
            disable_identity: When True, add Edge/Chromium flags that disable
                the Windows-account-based auto sign-in. Used during First
                Setup so a second MSA can actually log in.
            mobile: When True, launch Edge with an iPhone user agent and a
                mobile-sized viewport so Rewards credits the searches as
                mobile. When False, use the desktop viewport.

        Returns:
            webdriver.Edge: The configured WebDriver instance.

        Raises:
            RuntimeError: If profile_path is None (no account selected).
        """
        if not self.profile_path:
            raise RuntimeError(
                "No account selected: cannot start the browser. "
                "Create or select an account first."
            )

        if headless is None:
            headless = self.hide_browser

        options = Options()
        options.add_argument(f"--user-data-dir={self.profile_path}")
        options.add_argument("--profile-directory=Default")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument("--no-default-browser-check")
        options.add_argument("--no-first-run")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])

        if mobile:
            options.add_argument(f"--user-agent={self.MOBILE_USER_AGENT}")
            window_size = self.MOBILE_WINDOW_SIZE
        else:
            window_size = self.DESKTOP_WINDOW_SIZE
        options.add_argument(f"--window-size={window_size}")

        if disable_identity:
            # Kill the various Chromium/Edge paths that silently sign the user
            # in with the Windows-level Microsoft identity.
            options.add_argument(
                "--disable-features=msImplicitSignin,AadSsoUrlInterceptionEnabled,"
                "WebOtpBackendAuto,IdentityConsistency,msIdentityWebSignIn,"
                "msEdgeIdentitySyncInterception"
            )
            options.add_argument("--disable-sync")

        if headless:
            options.add_argument("--headless=new")
            # Disabled to allow the "browse 30 min" task to progress.
            # options.add_argument("--disable-gpu")
            options.add_argument("--window-position=-32000,-32000")

        _driver = webdriver.Edge(options=options)
        _fail_fast_once_closed(_driver)
        try:
            _driver.set_page_load_timeout(DEFAULT_PAGE_LOAD_TIMEOUT)
        except Exception:
            pass

        if mobile:
            # Turn the session into a genuine mobile one at the engine level.
            # Beyond the UA string, this makes `navigator.maxTouchPoints > 0`,
            # `window.matchMedia("(pointer: coarse)")` true, the viewport match
            # iPhone metrics, and touch events fire for real — so sites that
            # fingerprint using the DOM/CSS touch surface see a real mobile.
            try:
                _driver.execute_cdp_cmd(
                    "Emulation.setTouchEmulationEnabled",
                    {"enabled": True, "maxTouchPoints": 5},
                )
                _driver.execute_cdp_cmd(
                    "Emulation.setEmitTouchEventsForMouse",
                    {"enabled": True, "configuration": "mobile"},
                )
                _driver.execute_cdp_cmd(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": self.MOBILE_VIEWPORT[0],
                        "height": self.MOBILE_VIEWPORT[1],
                        "deviceScaleFactor": 3,
                        "mobile": True,
                    },
                )
                # No userAgentMetadata on purpose: Safari doesn't implement
                # User-Agent Client Hints, so a real iPhone sends no
                # Sec-CH-UA-* headers and has no navigator.userAgentData.
                # Leaving the metadata out makes Edge stop sending them too.
                _driver.execute_cdp_cmd(
                    "Emulation.setUserAgentOverride",
                    {
                        "userAgent": self.MOBILE_USER_AGENT,
                        "platform": "iPhone",
                    },
                )
            except Exception as e:
                # CDP is best-effort; fall back to the UA+window-size flags.
                if self.logger:
                    self.logger(
                        f"[WARNING] Mobile CDP emulation failed, falling back to flags: {short_error(e)}"
                    )

        return _driver

    def close_running_edge(self):
        """
        Close running Edge processes to avoid conflicts with the Selenium profile.
        Kept as a no-op for backward compatibility; per-account profiles make this
        generally unnecessary.
        """
        return
