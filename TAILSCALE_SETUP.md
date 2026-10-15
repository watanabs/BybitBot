# Use Basis from your other devices

The trading engine runs on this Windows PC. Tailscale gives your own devices a
private connection to its dashboard. You do not need Vercel, Netlify, or router
port forwarding.

1. Install [Tailscale](https://tailscale.com/download) on this PC and sign in.
2. Double-click **Start_Basis_Remote.bat** in this folder. It prepares account
   access, starts the dashboard in the background, and enables private HTTPS
   access through Tailscale Serve. If Tailscale prints an HTTPS setup link, open
   it, finish that setup, and rerun the launcher.
3. Install Tailscale on your phone or other computer. Sign in with the **same
   account** and turn the connection on.
4. Open the private `https://...ts.net` address printed by the launcher in that
   device's browser. Start in **Paper** mode and press **Start engine** when ready.

Keep the PC on, connected to the internet, and awake while trading. In Windows
Settings > System > Power & battery (or Power & sleep), set sleep to **Never**
while plugged in. The display may turn off. On a laptop, check the lid-close
setting if you intend to close the lid. Stop losses and take profits are checked
by the bot on this PC; they stop being monitored if it sleeps or the engine stops.

After reboot, sign in to Windows and run **Start_Basis_Remote.bat** again. Serve
keeps its own background configuration, but the dashboard and engine do not
automatically start at boot. The launcher opens only the dashboard; it does not
start trading. Closing the browser or launcher does not stop its background
dashboard. Use **Pause entries** or **Stop engine** in the dashboard.

Only the configured Tailscale account is accepted remotely. The backend remains
bound to `127.0.0.1`; Serve supplies verified account identity and handles HTTPS.
Session and same-origin checks still protect trading controls. Credentials stay
on this PC. Shared users and tagged devices are not granted dashboard access.
Do not enable Tailscale Funnel or change the backend to listen on every network
interface. The launcher refuses an existing public Funnel or conflicting Serve
route instead of replacing another service.

Private access configuration is saved in `runtime/remote-access.json`. If you
change Tailscale accounts or rename this PC's Tailscale hostname, stop the engine
and dashboard before reviewing/updating that file. Do not share `.env` or the
runtime folder. To disconnect private HTTPS access, use:

```powershell
& 'C:\Program Files\Tailscale\tailscale.exe' serve --https=443 off
```

This disconnects remote access; it does not stop an engine that is running.

References: [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)
and [background Serve behavior](https://tailscale.com/docs/reference/tailscale-cli/serve).
