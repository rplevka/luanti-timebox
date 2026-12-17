# Timebox mod manual checklist

Run this on Fedora against a test service. The automated suite covers the
service and the mod's state/API modules; the Luanti client lifecycle is
verified here.

1. Install the mod in one game and set `secure.http_mods = timebox`,
   `timebox.service_url`, and `timebox.token` in `minetest.conf`.
2. Create a kid and a Luanti name in the admin page, and grant 10 minutes.
3. Start a local world. The HUD shows a live countdown and the heartbeat log on
   the service shows a session. Under 10 minutes the HUD turns soft red; in the
   last minute it pulses red and white.
4. Grant another 5 minutes while playing. The HUD increases after the next
   heartbeat, and the player is not kicked.
5. Reduce the balance to 20 seconds. The player is kicked within one
   heartbeat interval and the ledger records the usage.
6. Rejoin. The player is refused with "No time left."
7. Grant 10 minutes and rejoin. The balance is available again.
8. Switch to a second local world. The first session ends, the second starts,
   and the remaining balance is the same.
9. Rejoin the first world immediately. The same client replaces its own
   session; there is no 90-second wait.
10. Stop the service while a session is active. Heartbeats fail, and the
    player is kicked at the local deadline. Rejoin with the service stopped:
    the join is refused.
11. Restart the service. Rejoin. The pending state settles the old session
    and a new session starts with the correct balance.
12. Rename the Luanti player to an unregistered name. Joining is refused with
    "Ask a parent to set up your Luanti account."
13. Disable the mod or use a world without it. Confirm that this is expected:
    there is no enforcement without the mod.
14. Set **Administrate -> Playtime clock** to **Real time**, join, and
    accelerate in-game time. Confirm the HUD countdown still drops once per
    real second and the balance drops at real-time pace.
15. Switch to **In-game time**, rejoin, and accelerate in-game time again.
    Confirm the countdown and balance follow the accelerated clock.

Environment note: the OpenCode container cannot run a Luanti client, so steps
1-13 are handed to the parent for the Fedora verification run. The Lua sources
are syntax-checked and the state/API modules are unit-tested in the automated
suite.
