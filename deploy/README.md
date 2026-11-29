# Restricted Chromium deployment

These files preserve the additional hardening used for the verified local deployment. The main Dockerfile alone does **not** enforce outbound restrictions. No Obscura or Playwright browser bundles are downloaded; the application image installs Debian's Chromium package.

## Build

From the repository root:

```sh
docker build -t aliexpress-mcp:chromium-local .
docker build -f deploy/Dockerfile.runtime -t aliexpress-mcp:chromium-sandboxed deploy
docker build -f deploy/Dockerfile.proxy -t aliexpress-egress:local deploy
```

## Isolate

Choose an unused private subnet before creating networks; the addresses below are an example and must not overlap existing routes.

```sh
docker network create --internal --subnet 172.18.0.0/24 ae-isolated
docker network create ae-outbound
docker run -d --name ae-egress --network ae-outbound \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 64 --restart unless-stopped aliexpress-egress:local
docker network connect --alias ae-egress --ip 172.18.0.2 ae-isolated ae-egress
docker run -d --name aliexpress-mcp --network ae-isolated --ip 172.18.0.3 \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  --security-opt seccomp="$(pwd)/deploy/chromium-seccomp.json" \
  --tmpfs /tmp:rw,nosuid,nodev,size=512m,mode=1777 \
  --tmpfs /home/mcp:rw,nosuid,nodev,size=64m,uid=10001,gid=10001 \
  --shm-size 256m --cpus 2 --pids-limit 256 --restart unless-stopped \
  -e AE_PROXY_SERVER=http://ae-egress:3128 \
  -e HTTPS_PROXY=http://ae-egress:3128 -e HTTP_PROXY=http://ae-egress:3128 \
  -e NO_PROXY=127.0.0.1,localhost -e AE_MAX_CONCURRENT=1 \
  -e AE_BROWSER_ATTEMPTS=1 -e OTEL_SDK_DISABLED=true \
  aliexpress-mcp:chromium-sandboxed
```

No host files, secrets, browser profiles or Docker socket are mounted. No ports are published. The host can reach `http://172.18.0.3:8000/mcp` on the internal bridge; it is unauthenticated, so local host processes are trusted. Health is `/healthz`.

Chromium's namespace sandbox remains enabled. The wrapper disables only the setuid helper, **not** the sandbox. `chromium-seccomp.json` derives from Moby v26.1.5's default profile with clone/setns/unshare/chroot allowed for namespace sandbox setup. Verify `chrome://sandbox` on your host; do not replace this with privileged mode, SYS_ADMIN, unconfined seccomp or `--no-sandbox`.

The proxy accepts CONNECT443 only for aliexpress.com, alicdn.com and aliexpress-media.com plus subdomains; all resolved addresses must be public. The application container has no outbound route. Unapproved tracking domains are refused, but first-party analytics, recommendations and multiple API/fallback requests still occur. DNS queries and the host kernel are not an absolute security boundary; containers reduce risk, not prove third-party dependencies harmless.

## Verification and limits

```sh
python3 -m unittest discover -s deploy -p 'test_egress_proxy.py'
pytest tests/ -q
curl -fsS http://172.18.0.3:8000/healthz
```

Verified locally: 93 application tests, two proxy tests, active Chromium namespace/seccomp sandbox, actual search results and full product details through MCP. Direct internet access and requests to unrelated domains/private-IP destinations were refused. Test again after updates.

The test host lacked Docker memory-controller support, so no enforced total-RAM limit is claimed. CPU/PID/tmpfs limits are distinct. Dependencies are not fully locked; keep tested image digests and audit rebuilds. Default market remains Germany/EUR/de_DE.

MCP clients should disable server-initiated LLM sampling and use a 180-second tool timeout. Hermes example:

```yaml
mcp_servers:
  aliexpress:
    url: http://172.18.0.3:8000/mcp
    timeout: 180
    sampling:
      enabled: false
```
