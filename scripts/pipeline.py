"""Build, test and deploy the current Git commit. Stops at the first failure.
Needs: git, docker, kind, kubectl, an activated venv and JWT_SECRET (32+ characters).
Usage: python scripts/pipeline.py"""
import os
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLUSTER = NAMESPACE = "scm-4142"
VERSION = "1.0.0"
KUBECTL = ["kubectl", "--context", f"kind-{CLUSTER}", "-n", NAMESPACE]
os.environ["PYTHONIOENCODING"] = "utf-8"

(ROOT / "evidence").mkdir(exist_ok=True)
log_file = None


def say(text):
    print(text, flush=True)
    log_file.write(text + "\n")
    log_file.flush()


def run(*command, cwd=ROOT, check=True, input=None):
    say("$ " + " ".join(map(str, command)))
    result = subprocess.run([str(c) for c in command], cwd=cwd, input=input, text=True, encoding="utf-8",
                            errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    say(result.stdout.rstrip())
    if check and result.returncode != 0:
        say(f"PIPELINE FAILED (exit {result.returncode})")
        sys.exit(1)
    return result.stdout


def wait_healthy(url="http://127.0.0.1:8000"):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(60):
        try:
            opener.open(url + "/health", timeout=1)
            return
        except OSError:
            time.sleep(1)
    say("PIPELINE FAILED: service did not become healthy")
    sys.exit(1)


def test_containers(images):
    say("\n=== Run both containers with Docker ===")
    run("docker", "network", "create", "scm-4142-net", check=False)
    run("docker", "rm", "-f", "capacity", "booking", check=False)
    try:
        run("docker", "run", "-d", "--name", "capacity", "--network", "scm-4142-net", images["capacity"])
        # "-e JWT_SECRET" passes the value from the environment without printing it.
        run("docker", "run", "-d", "--name", "booking", "--network", "scm-4142-net",
            "-p", "127.0.0.1:8000:8000", "-e", "JWT_SECRET",
            "-e", "CAPACITY_GRPC_TARGET=capacity:50051", images["booking"])
        wait_healthy()
        run("docker", "ps")
        run(sys.executable, "scripts/demo.py")
        run("docker", "logs", "capacity")
    finally:
        run("docker", "rm", "-f", "booking", "capacity", check=False)
        run("docker", "network", "rm", "scm-4142-net", check=False)


def deploy(images, tag, source):
    say("\n=== Deploy to kind ===")
    if CLUSTER not in run("kind", "get", "clusters").split():
        run("kind", "create", "cluster", "--name", CLUSTER)
    for image in images.values():
        run("kind", "load", "docker-image", image, "--name", CLUSTER)
    run(*KUBECTL[:3], "apply", "-f", source / "k8s" / "namespace.yaml")

    with tempfile.TemporaryDirectory() as private:  # the Secret never enters Git or the log
        env_file = Path(private) / "jwt.env"
        env_file.write_text(f"JWT_SECRET={os.environ['JWT_SECRET']}\n")
        manifest = subprocess.run(KUBECTL + ["create", "secret", "generic", "jwt", f"--from-env-file={env_file}",
                                             "--dry-run=client", "-o", "yaml"],
                                  check=True, capture_output=True, text=True).stdout
    run(*KUBECTL, "apply", "-f", "-", input=manifest)

    for name in ("capacity", "booking"):
        rendered = (source / "k8s" / f"{name}.yaml").read_text().replace("__TAG__", tag)
        run(*KUBECTL, "apply", "-f", "-", input=rendered)
    for name in ("capacity", "booking"):
        run(*KUBECTL, "rollout", "restart", f"deployment/{name}")
        run(*KUBECTL, "rollout", "status", f"deployment/{name}", "--timeout=180s")
    run(*KUBECTL, "get", "deployments,pods,services", "-o", "wide")


def test_cluster():
    say("\n=== Test the cluster through port-forwarding ===")
    forward = subprocess.Popen(KUBECTL + ["port-forward", "service/booking", "8000:8000"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_healthy()
        run(sys.executable, "scripts/demo.py")
    finally:
        forward.terminate()
        forward.wait()

    say("\n=== Pod replacement ===")
    run(*KUBECTL, "get", "pods")
    run(*KUBECTL, "delete", "pod", "-l", "app=capacity")
    run(*KUBECTL, "rollout", "status", "deployment/capacity", "--timeout=180s")
    run(*KUBECTL, "get", "pods")


def main():
    global log_file
    if len(os.getenv("JWT_SECRET", "")) < 32:
        sys.exit("Set JWT_SECRET (32+ characters) first")
    if subprocess.run(["git", "status", "--porcelain", "--", ".", ":!evidence"], cwd=ROOT,
                      capture_output=True, text=True, check=True).stdout.strip():
        sys.exit("Commit your changes first: the pipeline runs from a Git commit")
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.strip()
    tag = f"{VERSION}-{sha}"
    log_path = ROOT / "evidence" / f"pipeline-{sha}.log"
    with open(log_path, "w", encoding="utf-8") as log_file, tempfile.TemporaryDirectory() as work:
        say(f"Pipeline for commit {sha}, {datetime.now().isoformat(timespec='seconds')}")
        source = Path(work) / "src"
        archive = Path(work) / "src.tar"
        run("git", "archive", "--format=tar", "-o", archive, "HEAD")
        with tarfile.open(archive) as tar:
            tar.extractall(source, filter="data")

        say("\n=== Tests ===")
        (source / "generated").mkdir(exist_ok=True)
        run(sys.executable, "-m", "grpc_tools.protoc", "-Iproto", "--python_out=generated",
            "--pyi_out=generated", "--grpc_python_out=generated", "proto/capacity.proto", cwd=source)
        run(sys.executable, "-m", "pytest", "-v", cwd=source)

        say("\n=== Build images ===")
        images = {name: f"scm-4142-{name}:{tag}" for name in ("booking", "capacity")}
        for name, image in images.items():
            run("docker", "build", "-f", f"Dockerfile.{name}", "-t", image, ".", cwd=source)
        run("docker", "images", "--filter", "reference=scm-4142-*")

        test_containers(images)
        deploy(images, tag, source)
        test_cluster()
        say("\nPIPELINE SUCCEEDED")
    print(f"Log: {log_path}")


if __name__ == "__main__":
    main()
