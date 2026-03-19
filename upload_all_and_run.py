"""
upload_all_and_run.py — Upload all pipeline files to the VPS and run the pipeline.

Credentials are read from environment variables (or a local .env file):
    SERVER_HOST  — VPS IP address
    SERVER_USER  — SSH username (default: root)
    SERVER_PASS  — SSH password

Create a .env file in this directory (it is gitignored):
    SERVER_HOST=your.server.ip
    SERVER_USER=root
    SERVER_PASS=yourpassword
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

import paramiko

HOST = os.environ.get("SERVER_HOST", "")
USER = os.environ.get("SERVER_USER", "root")
PASS = os.environ.get("SERVER_PASS", "")

if not HOST or not PASS:
    print("ERROR: Set SERVER_HOST and SERVER_PASS in your .env file.")
    sys.exit(1)

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(HOST, username=USER, password=PASS, timeout=30)


def run(cmd, timeout=120):
    _, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    if out: sys.stdout.buffer.write(out.encode("utf-8")); sys.stdout.buffer.flush()
    if err: sys.stdout.buffer.write(("STDERR: " + err).encode("utf-8")); sys.stdout.buffer.flush()


HERE = str(Path(__file__).parent)

sftp = client.open_sftp()
files = {
    f"{HERE}/run_geopolitics_new.py":    "/root/news_agent/run_geopolitics.py",
    f"{HERE}/video_assembler_new.py":    "/root/news_agent/pipeline/video_assembler.py",
    f"{HERE}/pipeline_map_animator.py":  "/root/news_agent/pipeline/map_animator.py",
    f"{HERE}/pipeline_map_generator.py": "/root/news_agent/pipeline/map_generator.py",
    f"{HERE}/pipeline_article_image.py": "/root/news_agent/pipeline/article_image.py",
    f"{HERE}/pipeline_pexels.py":        "/root/news_agent/pipeline/pexels.py",
    f"{HERE}/pipeline_person_image.py":  "/root/news_agent/pipeline/person_image.py",
    f"{HERE}/geopolitics_new.py":        "/root/news_agent/channels/geopolitics.py",
}
for local, remote in files.items():
    sftp.put(local, remote)
    print(f"  uploaded: {remote}")
sftp.close()

print("\nSyntax checking...")
run("cd /root/news_agent && source venv/bin/activate && "
    "python -m py_compile "
    "pipeline/video_assembler.py "
    "pipeline/pexels.py "
    "pipeline/person_image.py "
    "pipeline/article_image.py "
    "run_geopolitics.py && echo 'All syntax OK'")

print("\n" + "=" * 60)
print("Running pipeline...")
print("=" * 60 + "\n")
cmd = "cd /root/news_agent && source venv/bin/activate && python run_geopolitics.py 2>&1"
_, stdout, _ = client.exec_command(cmd, timeout=660)
for line in iter(stdout.readline, ""):
    sys.stdout.buffer.write(line.encode("utf-8"))
    sys.stdout.buffer.flush()

client.close()
