#!/usr/bin/env python3
"""The workflow's loopback helpers, standard library only (Python 3.6 or newer).

    runner-service.py listener-uid <port>
        prints the uid of the process listening on 127.0.0.1:<port> (or
        0.0.0.0:<port>), nothing when none does
    runner-service.py forward [--port P] [--port-file FILE] --to-port T --to-uid U [--to-uid V] --log FILE
        a loopback TCP forwarder: every connection to 127.0.0.1:P is opened
        to 127.0.0.1:T and relayed only once /proc/net/tcp shows that
        whoever listens on T is one of the uids given, and that the socket
        at the other end of the connection is theirs too; otherwise it is
        closed before a byte is sent, and the refusal is logged. Whatever
        carries a credential to a loopback port another user could take goes
        through one, so that such a process never sees a runner token, a job
        token or a job's variables:
        - in front of GitLab (lib/launcher.sh): P is the endpoint's port,
          which the platform relays to, T the port GitLab listens on (U the
          owner's uid, and root for a port Docker publishes)
        - in front of a user's runners (lib/runner-start-template.sh): T is
          the GitLab's port when it runs on this node (U its owner's uid, or
          root) and the port of the user's own pw sessions connect when it
          runs on another cluster (U the user's uid)
        Without --port it takes a free port; with --port-file it writes the
        port there once it listens, so that its caller never has to pick a
        port ahead of it, which another user could take first
    runner-service.py status --port P --state FILE --web DIR
        serves the one-page status of the runners on 127.0.0.1:P under
        pw endpoints run, in the platform's look (DIR holds the vendored
        theme and the fonts); GET /api/status answers the same as JSON

/proc/net/tcp lists every TCP socket of the host with the uid that owns it,
readable by everyone, which is what makes a loopback port checkable without
root. A connection its listener has not accepted yet is listed with uid 0,
whoever the listener is, and what is written to it waits there for the
accept: the uid of the listening socket is the one that says who holds a
port, never the uid of the connection alone.
"""
import argparse
import asyncio
import html
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import time
from http.server import HTTPServer, SimpleHTTPRequestHandler
from socketserver import ThreadingMixIn

LOOPBACK = {"0100007F", "00000000"}


def tcp_sockets():
    """(local ip, local port, remote ip, remote port, state, uid) of every TCP socket."""
    rows = []
    try:
        with open("/proc/net/tcp") as f:
            next(f)
            for line in f:
                p = line.split()
                if len(p) < 8:
                    continue
                lip, lport = p[1].split(":")
                rip, rport = p[2].split(":")
                rows.append((lip, int(lport, 16), rip, int(rport, 16), p[3], int(p[7])))
    except OSError:
        pass
    return rows


def listener_uid(port):
    for lip, lport, _rip, _rport, state, uid in tcp_sockets():
        if state == "0A" and lport == port and lip in LOOPBACK:
            return uid
    return None


def port_owners(to_port, our_port):
    """From one reading of /proc/net/tcp: the uids listening on 127.0.0.1:to_port, and the
    uid of the socket at the other end of our connection to it (0 until it is accepted)."""
    listeners, peer = set(), None
    for lip, lport, rip, rport, state, uid in tcp_sockets():
        if lport != to_port or lip not in LOOPBACK:
            continue
        if state == "0A":
            listeners.add(uid)
        elif rport == our_port and rip == "0100007F":
            peer = uid
    return listeners, peer


def port_state(to_port, to_uids):
    """What a connection to the port the forwarder relays to would meet right now."""
    uid = listener_uid(to_port)
    if uid is None:
        return "down", "nothing listens on 127.0.0.1:%d" % to_port
    if uid not in to_uids:
        return "taken", "127.0.0.1:%d is held by uid %d, not by uid %s" % (
            to_port, uid, " or ".join(str(u) for u in to_uids))
    return "up", "127.0.0.1:%d, uid %d" % (to_port, uid)


def gitlab_answers(forward_port, host):
    """Whether the GitLab at the far end of the relay answers, asked through the forwarder."""
    try:
        conn = http.client.HTTPConnection("127.0.0.1", forward_port, timeout=10)
        conn.request("GET", "/-/activate/host", headers={"Host": host})
        status = conn.getresponse().status
        conn.close()
    except (OSError, http.client.HTTPException) as e:
        return False, str(e) or type(e).__name__
    return status == 200, "HTTP %d" % status


# ---------------------------------------------------------------- forwarder

class Forwarder:
    def __init__(self, port, to_port, to_uids, log_path, port_file=None):
        self.port = port
        self.to_port = to_port
        self.allowed = set(to_uids)
        self.log_path = log_path
        self.port_file = port_file

    def log(self, message):
        line = "%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), message)
        with open(self.log_path, "a") as f:
            f.write(line)

    async def pipe(self, reader, writer):
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError, asyncio.CancelledError):
            pass
        finally:
            try:
                if writer.can_write_eof():
                    writer.write_eof()
            except (ConnectionError, OSError):
                pass

    async def handle(self, client_reader, client_writer):
        try:
            gitlab_reader, gitlab_writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", self.to_port), 10)
        except (OSError, asyncio.TimeoutError) as e:
            self.log("refused: cannot connect to 127.0.0.1:%d: %s" % (self.to_port, e))
            client_writer.close()
            return
        our_port = gitlab_writer.get_extra_info("sockname")[1]
        listeners, peer = port_owners(self.to_port, our_port)
        if not listeners or not listeners <= self.allowed or (peer != 0 and peer not in self.allowed):
            self.log("refused: 127.0.0.1:%d is listened on by uid %s and our connection is held by uid %s, not by %s"
                     % (self.to_port, sorted(listeners) or None, peer, sorted(self.allowed)))
            gitlab_writer.close()
            client_writer.close()
            return
        try:
            await asyncio.gather(self.pipe(client_reader, gitlab_writer),
                                 self.pipe(gitlab_reader, client_writer))
        finally:
            for w in (gitlab_writer, client_writer):
                try:
                    w.close()
                except (ConnectionError, OSError):
                    pass

    def serve(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        server = loop.run_until_complete(asyncio.start_server(self.handle, "127.0.0.1", self.port))
        self.port = server.sockets[0].getsockname()[1]
        if self.port_file:
            with open(self.port_file + ".tmp", "w") as f:
                f.write("%d\n" % self.port)
            os.replace(self.port_file + ".tmp", self.port_file)
        self.log("forwarding 127.0.0.1:%d to 127.0.0.1:%d (uid %s)"
                 % (self.port, self.to_port, sorted(self.allowed)))
        loop.run_forever()


# -------------------------------------------------------------- status page

ICONS = {
    "success": "M8 14A6 6 0 1 0 8 2a6 6 0 0 0 0 12ZM5.25 8.25 7 10l3.5-4",
    "error": "M8 14A6 6 0 1 0 8 2a6 6 0 0 0 0 12ZM8 4.75v3.75M8 11h.01",
    "warning": "M7.13 2.5a1 1 0 0 1 1.74 0l5.5 9.75a1 1 0 0 1-.87 1.5H2.5a1 1 0 0 1-.87-1.5ZM8 6.5v2.75M8 11.25h.01",
    "running": "M14 8a6 6 0 1 1-6-6",
    "mark": "M14.25 8H12l-2 5.5-4-11L4 8H1.75",
}


def icon(name):
    return ('<svg class="icon" viewBox="0 0 16 16" width="1em" height="1em" fill="none" '
            'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" '
            'stroke-linejoin="round" aria-hidden="true"><path d="%s"/></svg>' % ICONS[name])


def badge(tone, text, glyph):
    return '<span class="badge badge-%s">%s%s</span>' % (tone, icon(glyph), html.escape(text))


def tail(path, lines):
    try:
        with open(path, errors="replace") as f:
            return "".join(f.readlines()[-lines:])
    except OSError:
        return ""


def pid_alive(path):
    try:
        with open(path) as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError):
        return None


class Status:
    def __init__(self, state_path):
        self.state_path = state_path

    def collect(self):
        with open(self.state_path) as f:
            state = json.load(f)
        runner_pid = pid_alive(os.path.join(state["run_dir"], "runner.pid"))
        forward_pid = pid_alive(os.path.join(state["run_dir"], "forward.pid"))
        gitlab, gitlab_detail = port_state(state["to_port"], state["to_uids"])
        if gitlab == "up" and state["route"] == "connect":
            answers, answer = gitlab_answers(state["forward_port"], state["gitlab_host"])
            if not answers:
                gitlab, gitlab_detail = "silent", "the relay to %s is up, GitLab does not answer through it (%s)" % (
                    state["session"], answer)
        jobs = []
        try:
            out = subprocess.run(["squeue", "-h", "-u", state["user"], "-o", "%i %j %T %M"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 universal_newlines=True, timeout=10).stdout
            jobs = [line.split(None, 3) for line in out.splitlines() if line.startswith("ci-") or " ci-" in line]
        except (OSError, subprocess.SubprocessError):
            pass
        state.update({
            "runner_pid": runner_pid, "forward_pid": forward_pid,
            "gitlab_state": gitlab, "gitlab_detail": gitlab_detail,
            "runner_log": tail(os.path.join(state["runner_root"], "runner.log"), 40),
            "forward_log": tail(os.path.join(state["run_dir"], "forward.log"), 10),
            "slurm_jobs": jobs,
            "now": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
        return state

    def page(self):
        s = self.collect()
        e = html.escape
        runner_badge = (badge("success", "running", "success") if s["runner_pid"]
                        else badge("error", "stopped", "error"))
        connect = s["route"] == "connect"
        gitlab_badge = {
            "up": badge("success", "reachable", "success"),
            "down": badge("error", "relay stopped" if connect else "not listening", "error"),
            "taken": badge("error", "port taken over", "error"),
            "silent": badge("error", "not answering", "error"),
        }[s["gitlab_state"]]
        rows = "".join(
            "<tr><td>%s</td><td>%s</td><td><code>%s</code></td><td>%s</td><td>%s</td></tr>" % (
                e(r["kind"]), e(r["executor"]), e(", ".join(r["tags"])),
                "yes" if r["untagged"] else "no",
                runner_badge)
            for r in s["runners"])
        jobs = "".join("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td></tr>"
                       % tuple(e(c) for c in (j + ["", "", "", ""])[:4]) for j in s["slurm_jobs"])
        scope = ("%s <code>%s</code>" % (e(s["scope"]), e(s["path"]))) if s.get("scope") else e(s.get("path", ""))
        callout = ""
        if s["gitlab_state"] == "silent":
            callout = ('<div class="callout callout-error">%s<div><strong>GitLab is not reachable:</strong> %s. '
                       'Its session may be stopped or no longer shared with you, or the credential of the relay '
                       '(your API key, or the sign-in of this host) may have expired. The runners resume when '
                       'the GitLab at %s answers again under the same session name; otherwise delete this '
                       'session and add the runners again.</div></div>'
                       % (icon("error"), e(s["gitlab_detail"]), e(s["gitlab_url"])))
        elif s["gitlab_state"] != "up" and connect:
            callout = ('<div class="callout callout-error">%s<div><strong>GitLab is not reachable:</strong> %s. '
                       'The relay to %s (<code>pw sessions connect</code>) is not running, and the forwarder '
                       'refuses every connection without it; delete this session and add the runners again.'
                       '</div></div>' % (icon("error"), e(s["gitlab_detail"]), e(s["session"])))
        elif s["gitlab_state"] != "up":
            callout = ('<div class="callout callout-error">%s<div><strong>GitLab is not reachable:</strong> %s. '
                       'The forwarder refuses every connection until the GitLab at %s listens on this port again; '
                       'if it was restarted, delete this session and add the runners again.</div></div>'
                       % (icon("error"), e(s["gitlab_detail"]), e(s["gitlab_url"])))
        elif not s["runner_pid"]:
            callout = ('<div class="callout callout-warning">%s<div><strong>gitlab-runner is not running.</strong> '
                       'The end of its log is below; delete this session and add the runners again.</div></div>'
                       % icon("warning"))
        return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="30">
<title>GitLab runners</title>
<script>
(function () {
  var path = window.location.pathname || "/";
  if (!path.endsWith("/")) path += "/";
  var base = document.createElement("base");
  base.href = window.location.origin + path;
  document.head.appendChild(base);
  var theme = null;
  try { theme = window.localStorage.getItem("gitlab-runners-theme"); } catch (e) { theme = null; }
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
})();
</script>
<link rel="stylesheet" href="fonts.css">
<link rel="stylesheet" href="theme.css">
<link rel="stylesheet" href="styles.css">
</head>
<body>
<header class="page-header">
  <div class="page-header-trail">
    <span class="page-mark" aria-hidden="true">%(mark)s</span>
    <h1 class="page-title">GitLab runners</h1>
    <p class="page-description">CI runners of %(user)s on %(host)s</p>
  </div>
  <div class="page-actions">
    <button id="theme" class="btn btn-ghost" type="button" title="Light, dark or the device's">Theme</button>
  </div>
</header>
<main>
  %(callout)s
  <section class="panel">
    <div class="panel-header"><h2 class="panel-title">Where the jobs run</h2>
      <p class="panel-description">Every job of %(scope)s runs on this host as %(user)s, with that account's files, scheduler access and credentials. A job that calls <code>pw</code> needs <code>PW_API_KEY</code> as a masked CI/CD variable of the project.</p></div>
    <dl class="dl">
      <dt>GitLab</dt><dd><a href="%(gitlab_url)s" target="_blank" rel="noopener">%(gitlab_url)s</a> %(gitlab_badge)s <span class="muted mono">%(gitlab_detail)s</span></dd>
      <dt>Reached through</dt><dd><span class="mono">http://127.0.0.1:%(forward_port)s</span> <span class="muted">(%(reached)s)</span></dd>
      <dt>Runs as</dt><dd><span class="mono">%(user)s</span> on <span class="mono">%(host)s</span></dd>
      <dt>Runner directory</dt><dd><span class="mono">%(runner_root)s</span></dd>
      <dt>Session</dt><dd><span class="mono">%(run_slug)s</span>, started %(started)s; this page refreshes every 30 s (last %(now)s)</dd>
    </dl>
  </section>
  <section class="panel">
    <div class="panel-header"><h2 class="panel-title">Runners</h2></div>
    <table class="table">
      <thead><tr><th>Runner</th><th>Executor</th><th>Tags</th><th>Untagged jobs</th><th>Process</th></tr></thead>
      <tbody>%(rows)s</tbody>
    </table>
  </section>
  <section class="panel">
    <div class="panel-header"><h2 class="panel-title">SLURM jobs of the runners in the queue</h2></div>
    %(jobs_table)s
  </section>
  <section class="panel">
    <div class="panel-header"><h2 class="panel-title">gitlab-runner log</h2><p class="panel-description">The last 40 lines of <span class="mono">%(runner_root)s/runner.log</span></p></div>
    <pre class="code">%(runner_log)s</pre>
  </section>
  %(forward_section)s
</main>
<script>
(function () {
  var order = ["system", "light", "dark"], key = "gitlab-runners-theme", root = document.documentElement;
  var button = document.getElementById("theme");
  function current() { return root.dataset.theme || "system"; }
  function label() { button.textContent = "Theme: " + current(); }
  button.addEventListener("click", function () {
    var next = order[(order.indexOf(current()) + 1) %% order.length];
    if (next === "system") { delete root.dataset.theme; } else { root.dataset.theme = next; }
    try { if (next === "system") localStorage.removeItem(key); else localStorage.setItem(key, next); } catch (e) {}
    label();
  });
  label();
})();
</script>
</body>
</html>
""" % {
            "mark": icon("mark"), "user": e(s["user"]), "host": e(s["host"]), "callout": callout,
            "scope": scope, "gitlab_url": e(s["gitlab_url"]), "gitlab_badge": gitlab_badge,
            "gitlab_detail": e(s["gitlab_detail"]), "forward_port": s["forward_port"],
            "reached": ("a forwarder of this session to your <span class=\"mono\">pw sessions connect %s</span> "
                        "on port %d, the platform's relay to the GitLab's cluster; it checks that the relay "
                        "is yours" % (e(s["session"]), s["to_port"])) if connect
                       else "a forwarder of this session that checks the uid at the other end",
            "runner_root": e(s["runner_root"]), "run_slug": e(s["run_slug"]), "started": e(s["started"]),
            "now": e(s["now"]), "rows": rows,
            "jobs_table": ('<table class="table"><thead><tr><th>Job</th><th>Name</th><th>State</th><th>Time</th></tr></thead><tbody>%s</tbody></table>' % jobs)
                          if jobs else '<p class="empty">No job of the SLURM runner is queued or running.</p>',
            "runner_log": e(s["runner_log"]) or "(empty)",
            "forward_section": ('<section class="panel"><div class="panel-header"><h2 class="panel-title">Forwarder log</h2></div><pre class="code">%s</pre></section>' % e(s["forward_log"]))
                               if s["forward_log"] else "",
        }


class Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True


class Handler(SimpleHTTPRequestHandler):
    status = None
    extensions_map = dict(SimpleHTTPRequestHandler.extensions_map,
                          **{".css": "text/css", ".woff2": "font/woff2"})

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            body = self.status.page().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/status":
            body = json.dumps(self.status.collect(), indent=1).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        # The vendored theme and fonts, nothing else from the directory
        name = path.rsplit("/", 1)[-1]
        if name in ("theme.css", "fonts.css", "styles.css") or name.endswith(".woff2"):
            self.path = "/" + name
            return SimpleHTTPRequestHandler.do_GET(self)
        self.send_error(404)

    def log_message(self, format, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    p = sub.add_parser("listener-uid")
    p.add_argument("port", type=int)
    p = sub.add_parser("forward")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--port-file")
    p.add_argument("--to-port", type=int, required=True)
    p.add_argument("--to-uid", type=int, action="append", required=True)
    p.add_argument("--log", required=True)
    p = sub.add_parser("status")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--state", required=True)
    p.add_argument("--web", required=True)
    args = parser.parse_args()
    if not args.command:
        parser.error("a command is required")

    if args.command == "listener-uid":
        uid = listener_uid(args.port)
        print("" if uid is None else uid)
    elif args.command == "forward":
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        Forwarder(args.port, args.to_port, args.to_uid, args.log, args.port_file).serve()
    elif args.command == "status":
        Handler.status = Status(os.path.abspath(args.state))
        os.chdir(args.web)
        server = Server(("127.0.0.1", args.port), Handler)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        server.serve_forever()


if __name__ == "__main__":
    main()
