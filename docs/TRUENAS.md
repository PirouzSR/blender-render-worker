# TrueNAS

For TrueNAS 25.04 and later. TrueNAS installs catalog apps from one place only, its
[official catalog](https://github.com/truenas/apps); the address is fixed, and other repositories cannot be added.
So there are two ways to run the worker:

| | Custom app | Official catalog |
|---|---|---|
| Available | now | not yet; the app is ready in [`truenas/ix-dev`](../truenas/ix-dev/community/blender-render-worker) and has to be accepted by TrueNAS |
| Install | paste a YAML file | fill in a form |
| New version | TrueNAS notices it within a day | the same, after the bot of the catalog has picked it up |
| Install the update | one click, or [automatically](#update-automatically) | the same |

This guide describes the custom app. Its TrueNAS facts come from the source code of TrueNAS 25.04, 25.10 and 27.0,
checked on 2026-12-29. The custom app was installed on a real TrueNAS system, with version 0.1.0; not every step
below was checked there.

## 1. Prepare

1. **Dataset:** Datasets > Add Dataset, name `render-worker`, *Dataset Preset* **Apps**. The preset gives the user
   `apps` (568), under which the worker runs, the right to write. This must print `ok`; replace `tank` by the name
   of your pool:

   ```bash
   sudo docker run --rm --user 568:568 -v /mnt/tank/render-worker:/w busybox sh -c 'touch /w/test && rm /w/test && echo ok'
   ```

2. **NVIDIA card, if you have one:** Apps > Configuration > Settings > *Install NVIDIA Drivers* (in 27.0 *Enable
   NVIDIA GPU Support*). `nvidia-smi` in the TrueNAS shell then shows the card.
3. **Image:** fetch it now. It is large, and TrueNAS gives up when a first start takes too long.

   ```bash
   sudo docker pull ghcr.io/pirouzsr/blender-render-worker:latest
   ```

4. **Port:** TrueNAS does not check custom apps for conflicts. This must print nothing:

   ```bash
   sudo ss -ltnp | grep ':8000 '
   ```

5. **Token:** generate it once and keep it in your password manager.

   ```bash
   openssl rand -hex 32
   ```

## 2. Install

1. Copy [`truenas/custom-app.yaml`](../truenas/custom-app.yaml) to `custom-app.local.yaml`, a name that git ignores,
   and fill in the token and the path of the dataset there. With an NVIDIA card also switch on the block at the end.
   **Keep this file:** when the first start of a custom app fails, TrueNAS deletes the app and its YAML.
2. Apps > Discover Apps > ⋮ > *Install via YAML*, name `render-worker`, paste, save.

The app shows *Deploying* until its health check passes, usually within a minute. TrueNAS stores the token in plain
text in its app folder, readable by root only.

Do not make this port reachable from the internet: no tunnel, no port forwarding. To offer it on one address of
the NAS only, write the port as `"ADDRESS:8000:8000"`.

## 3. Check

From another computer in your network, in a copy of this repository. `read -rs` keeps the token out of the
shell history:

```bash
read -rs WORKER_API_TOKEN && export WORKER_API_TOKEN
```

```bash
python3 scripts/smoke_test.py http://NAS-ADDRESS:8000
```

It prints `/health`, renders a small film of 6 s and ends with `succeeded`. With an NVIDIA card look at two lines:

- `"gpu": {"state": "available", …}` names the card. With `unavailable`, `detail` says why, and jobs run on the
  CPU; see [troubleshooting](OPERATIONS.md#gpu).
- `"device": "gpu"` in the result of the film.

With `--full` at the end it renders the 28 s example in full size.

## Updates

The image has three tags per release:

| Tag | Moves to |
|---|---|
| `latest` | every release |
| `0.3` | every release of 0.3 |
| `0.3.0` | never |

TrueNAS looks once a day whether `latest` points to something new and then shows *Update available* on the app.
*Update* fetches the image and restarts the app. This needs Apps > Configuration > Settings > *Check for docker image
updates*, which is on by default. To stay on one version, write `:0.3.0` in the YAML.

An update stops a running film. It goes back to the queue and starts over with the new version. The previous image
stays on the pool, up to about 2.3 GB each time; delete it now and then under Apps > Configuration > *Manage Container
Images*.

### Update automatically

TrueNAS never installs app updates by itself, but a cron job can: System > Advanced Settings > Cron Jobs > Add, user
`root`, a quiet hour every day, and this command in one line:

```bash
if midclt call app.query '[["id","=","render-worker"],["state","!=","STOPPED"],["upgrade_available","=",true]]' | grep -q render-worker; then midclt call -j app.upgrade render-worker; fi
```

It does nothing when there is no update or the app is stopped. With the app from the official catalog the same
command works; replace the name in all three places by the name of your app.

Think about whether you want this: new versions then start without anyone looking. If one is bad, put the previous
version into the YAML, for example `:0.2.0`; the jobs in the dataset stay, but 0.2.0 cannot show the state of jobs that
0.3.0 made. TrueNAS 25.10 reports a failed update of a custom app as a success, so check now and then that the app is
running; the reason for a failure is in `/var/log/app_lifecycle.log`.

## Call it from n8n

1. Credentials > *Header Auth*: name `Authorization`, value `Bearer <token>`. Never put the token into a node.
2. Node *HTTP Request*: `GET http://NAS-ADDRESS:8000/health`, authentication *Generic > Header Auth*. Use the
   address of the NAS: inside n8n, `localhost` is n8n itself.
3. Execute it. It must return the same JSON as the check above.

If you want no open port at all, let both apps share a network:

```bash
sudo docker network create --ipv6=false render-net
```

- n8n app > Edit > Network Configuration > Networks: add `render-net` and, under *Containers*, `n8n`; it does not
  save without a container.
- In the YAML of the worker replace `ports:` and the line below it by the first line here, and put the rest at the
  very end of the file. n8n then calls `http://render-worker:8000`.

```yaml
    networks: ["render-net"]
networks:
  render-net:
    external: true
```

The worker returns paths, not files. To let n8n read the films, give its app read access to the folder `jobs` in the
dataset.

## Remove

Deleting the app also removes its image, but not the dataset with your films.
