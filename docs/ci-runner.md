# Self-hosted runner on the EC2 instance

The eval workflow (`.github/workflows/evals.yml`) runs on the instance itself,
so it uses the instance role for Bedrock and the real MCP servers. It never
runs unless you start it or label a PR `run-evals`, and it never merges.

Note: deploying from a branch replaces the code the live app runs (the
deploy keeps `.env`, nginx, certificates and `.htpasswd`). Untick "deploy" to
evaluate what is already running.

## 1. Create a runner user (recommended, not root)

```bash
sudo useradd -m -s /bin/bash ghrunner
sudo usermod -aG docker ghrunner
sudo chown -R ghrunner:ghrunner /root/turbofan-app   # or move the app to /srv/turbofan-app
```

If you keep the app in `/root/turbofan-app` and run the runner as root
instead, export `RUNNER_ALLOW_RUNASROOT=1` before `config.sh` and `run.sh`.

## 2. Register the runner

GitHub → repo → Settings → Actions → Runners → New self-hosted runner → Linux
x64. Run the commands it shows as `ghrunner` (download, then `config.sh` with
the one-time token). When asked for labels, add `turbofan-ec2`.

```bash
sudo -iu ghrunner
mkdir actions-runner && cd actions-runner
# paste the download + ./config.sh --url ... --token ... lines from GitHub
# labels: turbofan-ec2
exit
cd /home/ghrunner/actions-runner && sudo ./svc.sh install ghrunner && sudo ./svc.sh start
```

## 3. Point the workflow at the app

If the app is not in `/root/turbofan-app`, set a repository variable:
Settings → Secrets and variables → Actions → Variables → `TURBOFAN_APP_DIR`.

## 4. Run it

Actions → Agent evals → Run workflow → pick the branch and category (start
with `easy`). Or add the label `run-evals` to a PR: results appear as a PR
comment and as an artifact (`results.json`, `report.md`, `diagnosis.md`).

The instance needs `python3`, `python3-venv`, `curl`, `docker compose` and
(preferably) `rsync`.
