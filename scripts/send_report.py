"""Makes the weekly report card as a PDF and emails it.

Usage:  python scripts/send_report.py recap      (Tuesday full recap)
        python scripts/send_report.py preview    (Thursday game-week preview)

Steps: serves the site folder on this machine, opens report.html in headless Chrome (the same page you see in the hub), prints it to a PDF in
reports/, then emails the PDF. The email login comes from GitHub Secrets, never from a file:
  REPORT_SMTP_HOST, REPORT_SMTP_PORT (optional, 465 by default), REPORT_SMTP_USER, REPORT_SMTP_PASSWORD, REPORT_TO (optional, defaults to REPORT_SMTP_USER)
If the secrets are missing the PDF is still made and the run says so (it does not fail). Nothing is committed to the repo."""
import datetime
import email.message
import os
import shutil
import smtplib
import ssl
import subprocess
import sys
import threading
import time
import functools
import http.server
import socketserver

PORT = 8765


def find_chrome():
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        p = shutil.which(name)
        if p:
            return p
    return None


def serve():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a, **k):
            pass
    handler = functools.partial(Quiet, directory=".")
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def make_pdf(edition, out):
    chrome = find_chrome()
    if not chrome:
        sys.exit("Chrome was not found on this machine, so the PDF could not be made.")
    url = "http://127.0.0.1:%d/report.html%s" % (PORT, "?ed=preview" if edition == "preview" else "")
    cmd = [chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer", "--hide-scrollbars",
           "--virtual-time-budget=40000", "--run-all-compositor-stages-before-draw", "--print-to-pdf=" + out, url]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=240)
    if not os.path.exists(out) or os.path.getsize(out) < 5000:
        sys.exit("The PDF was not created. Chrome said: " + r.stderr.decode("utf-8", "replace")[-600:])
    print("PDF made: %s (%d KB)" % (out, os.path.getsize(out) // 1024))


def send(edition, pdf):
    host = os.environ.get("REPORT_SMTP_HOST", "").strip()
    user = os.environ.get("REPORT_SMTP_USER", "").strip()
    pw = os.environ.get("REPORT_SMTP_PASSWORD", "")
    to = os.environ.get("REPORT_TO", "").strip() or user
    port = int(os.environ.get("REPORT_SMTP_PORT", "").strip() or 465)
    if not (host and user and pw and to):
        print("Email login is not set up yet (add the REPORT_SMTP_* secrets on GitHub). The PDF was made but not emailed; it is saved with this run.")
        return False
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-5))).strftime("%b %d, %Y")
    name = "Weekly report card" if edition == "recap" else "Game week preview"
    msg = email.message.EmailMessage()
    msg["Subject"] = "Football Data Hub: %s, %s" % (name, today)
    msg["From"] = user
    msg["To"] = to
    msg.set_content("Your %s is attached as a PDF.\n\nYou can also open it live in the hub (Report tab) and print it from there." % name.lower())
    with open(pdf, "rb") as f:
        msg.add_attachment(f.read(), maintype="application", subtype="pdf", filename=os.path.basename(pdf))
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=60) as s:
            s.login(user, pw)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=60) as s:
            s.starttls(context=ctx)
            s.login(user, pw)
            s.send_message(msg)
    print("Emailed the %s to the address saved in the secrets." % name.lower())
    return True


def main():
    edition = "preview" if len(sys.argv) > 1 and sys.argv[1].lower() == "preview" else "recap"
    os.makedirs("reports", exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-5))).strftime("%Y-%m-%d")
    pdf = os.path.join("reports", ("Report-card-" if edition == "recap" else "Preview-") + stamp + ".pdf")
    httpd = serve()
    time.sleep(1)
    try:
        make_pdf(edition, pdf)
    finally:
        httpd.shutdown()
    try:
        send(edition, pdf)
    except Exception as e:
        print("The email could not be sent: %s. The PDF is saved with this run." % type(e).__name__)
        sys.exit(1)


if __name__ == "__main__":
    main()
