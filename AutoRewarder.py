"""
Main entry point for the MinecrosoftRewards application.

By default this script launches the desktop GUI (pywebview). When invoked
with the `--headless` flag — typically by the OS-level autostart entry
that the "Start with Windows/Linux" toggle installs — it delegates to
`AutoRewarder_CLI.main()`, which drives scheduled runs for every enabled
account without bringing up a window.

Usage:
    # GUI:
    python AutoRewarder.py

    # Headless / scheduled:
    python AutoRewarder.py --headless [--account <id-or-label>]
"""

import argparse
import os
import sys
import threading


def tray_icon_path(assets_dir, platform_name=None):
    """Return the platform-appropriate tray icon path (icon.ico on Windows, icon.png on Linux)."""
    plat = platform_name or sys.platform
    filename = "icon.ico" if plat == "win32" else "icon.png"
    return os.path.join(assets_dir, filename)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "--headless", action="store_true", help="Run in headless/background mode"
    )
    args, _ = parser.parse_known_args()

    # Delegate to the CLI runner when --headless is set. Any remaining args
    # (e.g., --account, --pc, --mobile) stay in sys.argv so the CLI parser
    # can consume them.
    if args.headless:
        if "--headless" in sys.argv:
            sys.argv.remove("--headless")

        from AutoRewarder_CLI import main as headless_main

        headless_main()
        sys.exit(0)

    # Only one window at a time: show the running app (maybe hidden in the tray)
    # and stop here, before anything reads or writes the shared files.
    from src import single_instance

    launch, channel = single_instance.claim_or_show_running()
    if launch != single_instance.FIRST:
        if launch == single_instance.STUCK:
            single_instance.tell_stuck()
        sys.exit(0)

    # GUI path — import webview + the API lazily so the headless path doesn't
    # pay for the pywebview import cost.
    import webview

    from src.api import AutoRewarderAPI
    from src.config import GUI_DIR, ASSETS_DIR
    from src.errors import short_error

    api = AutoRewarderAPI()
    window = webview.create_window(
        title="MinecrosoftRewards",
        url=os.path.join(GUI_DIR, "index.html"),
        js_api=api,
        width=640,
        height=840,
        resizable=False,
        background_color="#0b0716",
    )
    api.set_window(window)  # pass window reference to AutoRewarderAPI for logging

    # Secondary windows (History, Statistics) are independent pywebview windows.
    # pywebview keeps the process alive as long as ANY window is open, so once
    # the main window is genuinely closed — the X with close-to-tray off, or
    # "Exit" from the tray — we must tear the others down too, otherwise they
    # stay on screen and the app never actually quits. The `closed` event only
    # fires on a real close (the tray "hide" path returns from `closing`
    # without closing), so this is the right hook.
    def _destroy_secondary_windows(*_args):
        for other in list(webview.windows):
            if other is not window:
                try:
                    other.destroy()
                except Exception as e:
                    # Don't re-raise: that would abort teardown and leave the
                    # remaining windows open. Log to stdout (the main window is
                    # being destroyed, so evaluate_js logging isn't reliable
                    # here) and keep closing the rest.
                    print(
                        f"[WARNING] Could not close secondary window: {short_error(e)}"
                    )

    # Without a window a run or a First Setup would go on unseen and keep this
    # process alive, so the next launch could not open.
    def _stop_run_and_free_app(*_args):
        if channel is not None:
            channel.mark_closing()
        threading.Thread(target=api.shut_down).start()

    if window is not None:
        # In this order: closing the others can take a moment, and until the app
        # is marked as closing it would tell a new launch that it is open.
        window.events.closed += _stop_run_and_free_app
        window.events.closed += _destroy_secondary_windows
        if channel is not None:
            channel.show = lambda: single_instance.show_window(window)

    # User-controlled: when False, the X button quits the app normally and
    # we don't install the tray at all. Read once at startup — flipping the
    # toggle in Settings takes effect on next launch (consistent with how
    # hide_browser and autostart are persisted).
    close_to_tray = api.get_close_to_tray()

    allow_exit = {"value": False}

    def _install_tray(app_window):
        try:
            import pystray  # type: ignore
            from PIL import Image
        except Exception as e:
            print(f"[WARNING] Tray disabled: {short_error(e)}")
            return None

        def on_closing():
            if allow_exit["value"]:
                return True
            try:
                app_window.hide()
            except Exception:
                pass
            return False

        def on_show(icon, item):
            try:
                app_window.show()
            except Exception:
                pass

        def on_exit(icon, item):
            allow_exit["value"] = True
            try:
                icon.stop()
            except Exception:
                pass
            try:
                app_window.destroy()
            except Exception:
                pass

        try:
            with Image.open(tray_icon_path(ASSETS_DIR)) as img:
                image = img.copy()
        except Exception:
            image = Image.new("RGB", (64, 64), (0, 0, 0))

        menu = pystray.Menu(
            pystray.MenuItem("Open", on_show, default=True),
            pystray.MenuItem("Exit", on_exit),
        )
        icon = pystray.Icon("MinecrosoftRewards", image, "MinecrosoftRewards", menu)
        app_window.events.closing += on_closing
        icon.run_detached()
        return icon

    # Install the tray for its side effects (closing handler + detached icon
    # thread). The returned icon keeps itself alive via run_detached(), so we
    # don't need to hold a reference here.
    if close_to_tray:
        _install_tray(window)

    if sys.platform == "win32":
        icon_file = "icon.ico"
        webview.start(icon=os.path.join(ASSETS_DIR, icon_file))
    else:
        icon_file = "icon.png"
        webview.start(icon=os.path.join(ASSETS_DIR, icon_file), gui="qt")
