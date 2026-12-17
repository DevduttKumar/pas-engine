// PM2 process definitions for the PAS Engine host processes on a Raspberry Pi 5.
// Docker handles postgres/redis/freeswitch/ivr-listener (see pas-backend/docker).
// PM2 handles the three host processes below. All paths are resolved relative to
// this file's location, so it works from any clone directory.
//
// Usage (from the repo root, after the DEPLOYMENT.md steps):
//   pm2 start ecosystem.config.js
//   pm2 save && pm2 startup
const path = require('path');

const ROOT = __dirname;
const BACKEND = path.join(ROOT, 'pas-backend');
const DASHBOARD = path.join(ROOT, 'pas-dashboard');
const VENV_PYTHON = path.join(BACKEND, 'venv', 'bin', 'python');

module.exports = {
  apps: [
    {
      // FastAPI backend (uvicorn, single worker — see start_api.sh).
      name: 'pas-api',
      cwd: BACKEND,
      script: path.join(BACKEND, 'start_api.sh'),
      interpreter: 'bash',
      autorestart: true,
      max_memory_restart: '350M',
    },
    {
      // Next.js dashboard (standalone build output).
      // Requires `npm run build` + staging static assets first (see DEPLOYMENT.md).
      name: 'pas-dashboard',
      cwd: DASHBOARD,
      script: path.join(DASHBOARD, '.next', 'standalone', 'server.js'),
      interpreter: 'node',
      env: {
        PORT: '3000',
        HOSTNAME: '0.0.0.0',
        NODE_ENV: 'production',
      },
      autorestart: true,
      max_memory_restart: '250M',
    },
    {
      // LED GPIO daemon — must run on the host (Docker can't reach /dev/gpiomem).
      //
      // SYSTEM python3, deliberately NOT the venv. led_controller.py imports nothing but
      // the stdlib plus gpiozero, and gpiozero is an apt package (python3-gpiozero +
      // python3-lgpio) that a venv built from requirements.txt cannot see. Running it
      // under the venv is why the first client unit had ALL FOUR LEDs dead for five hours:
      // the import failed, the daemon silently swapped in a fake LED, and PM2 happily
      // reported it `online` with zero restarts.
      //
      // gpiozero is not in requirements.txt on purpose — it will not install on a dev Mac.
      name: 'pas-led',
      cwd: BACKEND,
      script: path.join(BACKEND, 'services', 'led_controller.py'),
      interpreter: 'python3',
      autorestart: true,
      max_memory_restart: '80M',
    },
    {
      // IP-config listener (Hercules) — must run on the host, not in Docker: it
      // reconfigures the host's own network interface via the pas-set-ip.sh sudo helper.
      // Must run as the user named in /etc/sudoers.d/pas-ip. Refuses every command
      // until a shared secret is set in Settings -> Network.
      name: 'pas-ipcfg',
      cwd: BACKEND,
      script: path.join(BACKEND, 'services', 'ip_config_listener.py'),
      interpreter: VENV_PYTHON,
      env: {
        // The interface the appliance is re-addressed on. Pinned rather than auto-detected:
        // detection follows the default route, and on a Pi that also has Wi-Fi up that is
        // wlan0 — so an operator asking to change "the IP" would silently re-address the
        // wrong interface. A station unit is always on wired eth0.
        //
        // Change this only for a site that genuinely operates over Wi-Fi.
        PAS_NET_IFACE: 'eth0',
      },
      autorestart: true,
      max_memory_restart: '80M',
    },
  ],
};
