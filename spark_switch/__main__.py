"""python3 -m spark_switch --demo     two made-up machines; no model runs and your settings are not read
python3 -m spark_switch            your own machines, for the apps on this computer
python3 -m spark_switch --lan      the same, also for your other devices, with a key
python3 -m spark_switch --meters   on another machine: lets Spark Switch see how busy it is"""
import argparse
import os
import signal
import sys
import threading
from pathlib import Path

from . import Problem, web
from .cluster import Cluster


def arguments(argv):
    p = argparse.ArgumentParser(prog="python3 -m spark_switch", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--demo", action="store_true", help="two made-up machines; your settings are not read")
    p.add_argument("--lan", action="store_true", help="let your other devices use it, with a key")
    p.add_argument("--meters", action="store_true", help="only tell another Spark Switch how busy this machine is, with a key (port 8346)")
    p.add_argument("--port", type=int, help="default 8343")
    p.add_argument("--host-name", action="append", default=[], help="an extra name this server answers to, e.g. box.local or host.docker.internal")
    p.add_argument("--folder", default=os.environ.get("SPARK_OS_FOLDER") or "~/.spark-os", help="where switch.yaml lives (default ~/.spark-os)")
    a = p.parse_args(argv)
    if a.meters and (a.demo or a.lan):
        p.error("--meters goes alone")
    a.port = a.port if a.port is not None else 8346 if a.meters else 8343
    return a


def serve(srv, close=lambda: None):
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        close()
        srv.server_close()


def main(argv=None):
    if sys.version_info < (3, 9):
        raise SystemExit("Spark Switch needs Python 3.9 or newer")
    args = arguments(argv)
    folder = Path(args.folder).expanduser().absolute()
    srv = web.reserve(args.port, args.lan or args.meters, "".join(w + " " for w, on in (("--meters", args.meters), ("--demo", args.demo), ("--lan", args.lan)) if on))
    try:
        if args.meters:
            key = web.kept_key(folder / "switch" / "meters-key")
            srv.RequestHandlerClass = web.meters(key, {"localhost", *(n.lower() for n in args.host_name)})
            print("The meters of this machine are on your home network. On the computer with Spark Switch,\nadd these two lines to this machine in ~/.spark-os/switch.yaml, and start it again:\n    stats: http://%s:%d\n    stats_key: %s" % (web.lan_address(), srv.server_address[1], key), flush=True)
            return serve(srv)
        if args.demo:
            from . import demo
            settings, _ = demo.build()
            cluster = Cluster(None, settings)
        else:
            cluster = Cluster(folder)
        key = web.secrets.token_urlsafe(32) if args.lan and args.demo else web.kept_key(folder / "switch" / "key") if args.lan else None
    except Problem as e:
        raise SystemExit("There is a mistake in %s: %s" % (folder / "switch.yaml", e)) from None
    except OSError as e:
        raise SystemExit("Can't use %s (%s)" % (e.filename or folder, e.strerror or e)) from None
    web.start(srv, web.Site(cluster), key, args.host_name)
    cluster.watch()
    serve(srv, cluster.close)


if __name__ == "__main__":
    main()
