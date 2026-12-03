"""Run the czhub GUI.

  python3 -m czhub.gui                 on the device (draws to the panel)
  python3 -m czhub.gui --demo          same, with sample data (no network)
  python3 -m czhub.gui --sim OUT KEYS  render to PNGs in OUT, feeding KEYS
                                       (comma-separated actions), demo data
"""
import argparse
import signal
import sys

from .. import config


def main(argv=None):
    p = argparse.ArgumentParser(prog="czhub.gui")
    p.add_argument("--demo", action="store_true", help="sample data, no network")
    p.add_argument("--setup", action="store_true", help="start with the setup flow")
    p.add_argument("--sim", nargs=2, metavar=("OUT_DIR", "KEYS"))
    p.add_argument("--signed-out", action="store_true")
    p.add_argument("--no-client-id", action="store_true")
    p.add_argument("--offline", action="store_true")
    args = p.parse_args(argv)

    from .app import App
    from .screens import HomeScreen, WelcomeScreen

    if args.demo or args.sim:
        from .demo import DemoHub
        hub = DemoHub(signed_in=not args.signed_out, can_sign_in=not args.no_client_id,
                      offline=args.offline)
    else:
        from ..service import Hub
        hub = Hub()

    if args.sim:
        from .display import PngOutput
        from .keys import ScriptedKeys
        out = PngOutput(args.sim[0])
        keys = ScriptedKeys([k for k in args.sim[1].split(",") if k])
        app = App(hub, out, keys, sync_tasks=True)
        first = WelcomeScreen() if args.setup else HomeScreen()
        app.push(first)
        app.run(on_frame=lambda img: out.snap())
        print(f"{out.n} frame(s) written to {args.sim[0]}")
        return 0

    from .display import Framebuffer
    from .keys import KeyReader
    try:
        fb = Framebuffer()
    except (OSError, RuntimeError) as e:
        print(f"Can't open the screen ({e}). Run on the CardputerZero, "
              "or add your user to the 'video' group.", file=sys.stderr)
        return 1
    keys = KeyReader()
    if not keys.ok:
        print("Warning: no keyboard found (add your user to the 'input' group).",
              file=sys.stderr)
    app = App(hub, fb, keys)

    def stop(*_):
        app.running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    show_setup = args.setup or not config.is_onboarded()
    app.push(WelcomeScreen() if show_setup else HomeScreen())
    try:
        app.run()
    finally:
        fb.clear()
        keys.close()
        fb.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
