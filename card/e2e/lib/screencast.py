"""Record a monitor or a window through the desktop's screen-cast portal (KDE, GNOME), with GStreamer.

    screencast.py OUT.mp4 [--source monitor|window] [--fps 15] [--stop-file PATH] [--token PATH]

The first run shows the desktop's own picker (what to share); the choice is kept in the token file, so the next runs
record at once. Recording stops, and the file is finished, on SIGINT/SIGTERM or when the stop file appears. Prints
"recording WxH" once frames are coming, so a caller knows when to start the action.

Needs python3 with `dbus` and `gi` (GStreamer with pipewiresrc and x264enc): all in a normal KDE/GNOME desktop.
"""

import argparse
import os
import signal
import subprocess
import sys
from pathlib import Path

import dbus
import dbus.mainloop.glib
import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst

BUS = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
SCREENCAST = "org.freedesktop.portal.ScreenCast"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--source", choices=["monitor", "window"], default="monitor")
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--stop-file", default="")
    ap.add_argument("--token", default=str(Path.home() / ".cache/knightly-review-video/screencast.token"))
    args = ap.parse_args()

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    Gst.init(None)
    loop = GLib.MainLoop()
    bus = dbus.SessionBus()
    portal = bus.get_object(BUS, PATH)
    sc = dbus.Interface(portal, SCREENCAST)
    sender = bus.get_unique_name()[1:].replace(".", "_")
    counter = [0]
    result: dict = {}

    def request(method, *params, **opts):
        """Call a portal method that answers through a Request object; returns its results dict."""
        counter[0] += 1
        token = f"kr{os.getpid()}_{counter[0]}"
        opts["handle_token"] = token
        path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
        done: list = []

        def on_response(code, res):
            done.append((int(code), res))
            loop.quit()

        bus.add_signal_receiver(on_response, "Response", "org.freedesktop.portal.Request", BUS, path)
        method(*params, dbus.Dictionary(opts, signature="sv"))
        loop.run()
        code, res = done[0]
        if code != 0:
            raise SystemExit(f"{method._method_name}: the portal answered {code} (2 = cancelled or refused)")
        return res

    token_file = Path(args.token)
    restore = token_file.read_text().strip() if token_file.exists() else ""

    res = request(sc.CreateSession, session_handle_token=f"kr{os.getpid()}")
    session = res["session_handle"]
    select = {
        "types": dbus.UInt32(2 if args.source == "window" else 1),
        "multiple": False,
        "cursor_mode": dbus.UInt32(2),
        "persist_mode": dbus.UInt32(2),
    }
    if restore:
        select["restore_token"] = restore
    request(sc.SelectSources, session, **select)
    res = request(sc.Start, session, "")
    if res.get("restore_token"):
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(str(res["restore_token"]))
        token_file.chmod(0o600)
    node = int(res["streams"][0][0])
    fd = sc.OpenPipeWireRemote(session, dbus.Dictionary({}, signature="sv"))
    fd_num = fd.take()

    # GStreamer here has no H.264 encoder: it hands raw frames (Y4M) to ffmpeg, which encodes them
    encoder = subprocess.Popen(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "yuv4mpegpipe",
            "-i",
            "-",
            "-vf",
            "scale=-2:min(ih\\,1080)",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            args.out,
        ],
        stdin=subprocess.PIPE,
    )
    pipeline = Gst.parse_launch(
        f"pipewiresrc fd={fd_num} path={node} do-timestamp=true ! videorate ! video/x-raw,framerate={args.fps}/1 "
        f"! videoconvert ! video/x-raw,format=I420 ! y4menc ! fdsink fd={encoder.stdin.fileno()}"
    )
    stopping = [False]

    def stop(*_):
        if not stopping[0]:
            stopping[0] = True
            pipeline.send_event(Gst.Event.new_eos())

    def poll():
        if args.stop_file and Path(args.stop_file).exists():
            stop()
        return not stopping[0]

    def on_message(_bus, msg):
        if msg.type == Gst.MessageType.EOS:
            loop.quit()
        elif msg.type == Gst.MessageType.ERROR:
            err, dbg = msg.parse_error()
            print("error:", err, dbg, file=sys.stderr)
            loop.quit()
        elif (
            msg.type == Gst.MessageType.STATE_CHANGED
            and msg.src == pipeline
            and msg.parse_state_changed()[1] == Gst.State.PLAYING
            and not result.get("said")
        ):
            result["said"] = True
            print("recording", flush=True)

    pipeline.get_bus().add_signal_watch()
    pipeline.get_bus().connect("message", on_message)
    for sig in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: (stop(), True)[1])
    GLib.timeout_add(200, poll)
    pipeline.set_state(Gst.State.PLAYING)
    loop.run()
    pipeline.set_state(Gst.State.NULL)
    encoder.stdin.close()
    encoder.wait()
    bus.call_blocking(BUS, session, "org.freedesktop.portal.Session", "Close", "", ())
    return 0


if __name__ == "__main__":
    sys.exit(main())
