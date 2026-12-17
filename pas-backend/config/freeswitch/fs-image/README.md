# fs-image — patched copies of the bytedesk/freeswitch image config

These are the **image's own** FreeSWITCH config files (from
`bytedesk/freeswitch:latest`, conf_dir `/usr/local/freeswitch/etc/freeswitch`),
copied out with small in-place edits, and **baked into a derived image** via
`../../docker/Dockerfile.freeswitch` (COPY). They are NOT bind-mounted: the image
entrypoint runs `sed -i` on these files at boot, which fails on a bind-mounted
file ("device busy") and crash-loops the container. COPY makes them regular files
the entrypoint can still sed.

They persist fixes that were previously applied only inside the running container
(and would be lost on `docker compose up --force-recreate`):

| File | Edit | Why |
|------|------|-----|
| `vars.xml` | `external_rtp_ip` / `external_sip_ip` set to `$${local_ip_v4}` (was `stun:stun.freeswitch.org`) | STUN advertised the WAN IP in SDP → no LAN audio |
| `default.xml` | removed the `<action application="sleep" data="10000"/>` in the default_password warning | 10s of dead air before the IVR answered |
| `internal.xml` | `enable-timer` uncommented and set to `false` | SIP session timers off |

## How to (re)generate on the Pi

Copy the current patched files out of the running container into this dir
(do this BEFORE recreating the container — Docker would otherwise create empty
mount targets and FreeSWITCH would fail to boot):

```bash
cd ~/pas-engine
D=pas-backend/config/freeswitch/fs-image
sudo docker cp pas-freeswitch:/usr/local/freeswitch/etc/freeswitch/vars.xml              $D/vars.xml
sudo docker cp pas-freeswitch:/usr/local/freeswitch/etc/freeswitch/dialplan/default.xml  $D/default.xml
sudo docker cp pas-freeswitch:/usr/local/freeswitch/etc/freeswitch/sip_profiles/internal.xml $D/internal.xml
```

Then rebuild the derived image and commit:
```bash
sudo docker compose -f pas-backend/docker/docker-compose.yml up -d --build freeswitch
git add pas-backend/config/freeswitch/fs-image pas-backend/docker/Dockerfile.freeswitch \
  && git commit -m "chore: persist patched FreeSWITCH image config" && git push
```

If the base image is ever upgraded, re-copy these files and re-apply the three edits.
